# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.core.mail.backends.locmem import EmailBackend

from plane.bgtasks import daily_report_task as task
from plane.bgtasks.email_notification_task import stack_email_notification
from plane.db.models import (
    EmailNotificationLog,
    Issue,
    IssueActivity,
    IssueAssignee,
    IssueComment,
    Project,
    ProjectMember,
    State,
    User,
    WorkspaceMember,
)
from plane.db.models.issue import DeliveryEntry
from plane.utils.daily_report import ai_facts, build_report, report_text

pytestmark = [pytest.mark.unit, pytest.mark.django_db, pytest.mark.usefixtures("mock_celery")]

NOW = datetime(2026, 12, 24, 12, 1, tzinfo=timezone.utc)
DAY = NOW.date()


@pytest.fixture
def team(create_user, workspace, settings, mocker, session_client):
    mocker.patch.object(task.timezone, "now", return_value=NOW)
    settings.CARD_SMTP_HOST = "test"
    settings.CARD_EMAIL_FROM = "test@example.org"
    settings.WEB_URL = "https://example.org"
    mocker.patch.object(task, "card_connection", return_value=EmailBackend())
    mocker.patch.object(task.send_daily_report, "delay", side_effect=task.send_daily_report.run)
    summary = mocker.patch.object(task, "summarize_daily_report", return_value="已核查提交 <test>")
    project = Project.objects.create(name="项目一", identifier="TEAM", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, role=20)
    employee = User.objects.create(username="employee", display_name="李明", email="li@example.org")
    WorkspaceMember.objects.create(workspace=workspace, member=employee, role=15)
    ProjectMember.objects.create(project=project, member=employee, role=15)
    todo = State.objects.create(project=project, name="进行中", group="started", default=True)
    done = State.objects.create(project=project, name="Done", group="completed")
    cancelled = State.objects.create(project=project, name="Cancelled", group="cancelled")
    url = f"/api/workspaces/{workspace.slug}/projects/{project.id}/daily-reports/"
    config = {
        "summary_enabled": True,
        "summary_time": "20:00",
        "recipients": [str(create_user.id)],
        "personal_enabled": True,
        "personal_time": "20:00",
    }

    def card(title, owner=employee, state=todo, **kwargs):
        issue = Issue.objects.create(project=project, state=state, name=title, **kwargs)
        if owner:
            IssueAssignee.objects.create(project=project, issue=issue, assignee=owner)
        return issue

    return SimpleNamespace(
        url=url,
        admin=create_user,
        employee=employee,
        config=config,
        card=card,
        project=project,
        summary=summary,
        done=done,
        cancelled=cancelled,
        client=session_client,
    )


def test_settings_permissions_and_recipients(team, workspace, create_bot_user):
    client, url, config = team.client, team.url, team.config
    WorkspaceMember.objects.create(workspace=workspace, member=create_bot_user, role=15)
    ProjectMember.objects.create(project=team.project, member=create_bot_user, role=15)
    response = client.get(url)
    assert response.status_code == 200, response.data
    assert not response.data["settings"]["personal_enabled"]
    assert not response.data["settings"]["summary_enabled"]
    assert len(response.data["members"]) == 2
    assert response.data["mail_ready"]
    assert not response.data["ai_ready"]
    task.dispatch_daily_reports()
    assert not EmailNotificationLog.objects.exists()
    for patch in (
        {"recipients": []},
        {"recipients": [str(uuid4())]},
        {"recipients": [str(create_bot_user.pk)]},
        {"summary_time": "24:00"},
        {"personal_time": "19:60"},
    ):
        assert client.put(url, {**config, **patch}, format="json").status_code == 400
    response = client.put(url, {**config, "recipients": config["recipients"] * 2}, format="json")
    assert response.data == config
    assert client.get(url).data["settings"] == config
    client.force_authenticate(team.employee)
    for suffix in ("", "?history=1", "?preview=1"):
        assert client.get(url + suffix).status_code == 403
    assert client.put(url, config, format="json").status_code == 403


def test_dispatch_scoping_transitions_and_duplicate_runs(team, workspace, mailoutbox):
    assert team.client.put(team.url, team.config, format="json").status_code == 200
    active = team.card("修复分页", target_date=DAY - timedelta(days=2), description_html="<p>核验游标</p>")
    finished = team.card("回归验证", state=team.done, target_date=DAY - timedelta(days=1))
    team.card("另一人的卡片", owner=team.admin, target_date=DAY)
    team.card("未分配工作", owner=None)
    team.card("取消需求", state=team.cancelled, target_date=DAY - timedelta(days=20))
    team.card("草稿卡", is_draft=True)
    team.card("归档卡", archived_at=DAY)
    team.card("已删除卡", deleted_at=NOW)
    other = Project.objects.create(workspace=workspace, name="项目二", identifier="OTHER")
    Issue.objects.create(project=other, name="外部项目")
    IssueComment.objects.create(
        project=team.project,
        issue=finished,
        actor=team.employee,
        external_source="plane-closure",
        comment_html="<p>【关单结果】回归通过</p>",
    )
    IssueComment.objects.create(
        project=team.project,
        issue=active,
        actor=team.admin,
        comment_html="<p>管理员评论</p>",
    )
    for author, minutes in ((team.employee, 50), (team.admin, 10)):
        DeliveryEntry.objects.create(issue=active, author=author, kind="actual", day=DAY, minutes=minutes)
    IssueActivity.objects.create(
        project=team.project, issue=active, field="target_date", old_value="2026-12-19", new_value="2026-12-22"
    )
    preview = team.client.get(team.url + "?preview=1").data["text"]
    assert "今日顺延 1 张（合计 3 天）" in preview
    assert "今日完成 1" in preview and "其中晚交 1" in preview
    assert "当前逾期 1 张（合计 2 天）" in preview
    assert "共 5 张" in preview
    assert not mailoutbox
    team.summary.assert_not_called()
    task.dispatch_daily_reports()
    task.dispatch_daily_reports()
    assert len(mailoutbox) == 3
    summary = next(m for m in mailoutbox if "项目进度" in m.subject)
    assert summary.to == [team.admin.email]
    assert "今日登记工时 60 分钟" in summary.body and "未分配工作" in summary.body
    assert "回归通过" in summary.body
    personal = next(m for m in mailoutbox if m.to == [team.employee.email])
    assert "今日登记工时 50 分钟" in personal.body
    assert "已核查提交" in personal.body
    assert "<test>" not in personal.alternatives[0].content and "&lt;test&gt;" in personal.alternatives[0].content
    assert "另一人的卡片" not in personal.body and "未分配工作" not in personal.body
    assert "https://example.org/test-workspace/browse/TEAM-1" in personal.body
    for message in mailoutbox:
        for title in ("外部项目", "归档卡", "草稿卡", "已删除卡"):
            assert title not in message.body
    assert team.summary.call_count == 2
    prompt = next(call.args[0] for call in team.summary.call_args_list if "核验游标" in call.args[0])
    assert "另一人的卡片" not in prompt and "管理员评论" not in prompt and "回归通过" in prompt
    assert team.employee.email not in prompt
    history = team.client.get(team.url + "?history=1").data["results"]
    assert len(history) == 3 and all(log["status"] == "sent" for log in history)
    assert all(
        set(data) == {"status", "day", "time"} for data in EmailNotificationLog.objects.values_list("data", flat=True)
    )


def test_beijing_boundaries_and_no_historical_or_future_only_email(team, mailoutbox):
    client, url, config = team.client, team.url, team.config
    client.put(url, {**config, "summary_time": "21:00"}, format="json")
    old = team.card("历史完成", state=team.done)
    future = team.card(
        "下周任务",
        state=State.objects.create(project=team.project, name="Todo", group="unstarted"),
        start_date=DAY + timedelta(days=5),
    )
    midnight = datetime(2026, 12, 23, 16, tzinfo=timezone.utc)
    prior = midnight - timedelta(seconds=1)
    Issue.objects.filter(pk__in=[old.pk, future.pk]).update(created_at=prior, updated_at=prior)
    Issue.objects.filter(pk=old.pk).update(completed_at=prior)
    task.dispatch_daily_reports()
    assert not mailoutbox
    Issue.objects.filter(pk=old.pk).update(completed_at=midnight)
    team.summary.return_value = None
    task.dispatch_daily_reports()
    assert len(mailoutbox) == 1
    assert "AI 暂不可用" in mailoutbox[0].body
    assert "历史完成" in mailoutbox[0].body and "今日完成 1" in mailoutbox[0].body
    assert "下周任务" not in mailoutbox[0].body
    assert EmailNotificationLog.objects.get().data["status"] == "fallback"


def test_worker_rechecks_membership_and_enabled_settings(team, mailoutbox, settings):
    team.card("待处理")
    team.client.put(team.url, team.config, format="json")
    task.send_daily_report.delay.side_effect = None
    task.dispatch_daily_reports()
    assert task.send_daily_report.delay.call_count == 2
    settings.CARD_SMTP_HOST = ""
    stack_email_notification()
    assert EmailNotificationLog.objects.filter(processed_at=None).count() == 2
    ProjectMember.objects.filter(member=team.employee).update(is_active=False)
    team.client.put(team.url, {**team.config, "summary_enabled": False}, format="json")
    for pk in EmailNotificationLog.objects.values_list("pk", flat=True):
        task.send_daily_report(str(pk))
    team.summary.assert_not_called()
    assert not mailoutbox
    assert EmailNotificationLog.objects.filter(data__status="skipped").count() == 2


def test_model_input_budget_and_all_card_details(team):
    team.card("测试 <html>", description_html="<p>" + "a" * 500 + "</p>")
    report = build_report(team.project, DAY, team.employee.pk)
    assert "测试 <html>" in report_text(report)
    report["cards"] *= 100
    prompt = ai_facts(report)
    assert "篇幅限制" in prompt and len(prompt) <= 24000
    assert report_text(report).count("测试 <html>") == 100


def test_queue_across_midnight_uses_scheduled_day(team, mailoutbox, mocker):
    team.card("前日任务", state=team.done)
    team.client.put(team.url, {**team.config, "summary_time": "23:59", "personal_time": "23:59"}, format="json")
    midnight = NOW.replace(hour=16, minute=0)
    mocker.patch.object(task.timezone, "now", return_value=midnight)
    team.card("次日任务")
    task.dispatch_daily_reports()
    assert len(mailoutbox) == 2
    for message in mailoutbox:
        assert str(DAY) in message.subject and "今日完成 1" in message.body
        assert "次日任务" not in message.body
        assert "前日任务" in message.body


def test_instance_smtp_and_unavailable_provider(team, settings, mailoutbox, mocker):
    settings.CARD_SMTP_HOST = ""
    mocker.patch.object(
        task, "get_email_configuration", return_value=("test", "", "", 587, "1", "0", "mail@example.org")
    )
    team.card("今天的任务")
    team.summary.side_effect = RuntimeError("provider error")
    team.client.put(team.url, {**team.config, "summary_enabled": False}, format="json")
    task.dispatch_daily_reports()
    assert len(mailoutbox) == 1
    assert mailoutbox[0].from_email == "mail@example.org"
    assert "AI 暂不可用" in mailoutbox[0].body and "今天的任务" in mailoutbox[0].body


def test_smtp_retries_do_not_duplicate_delivery(team, mailoutbox, mocker):
    from celery.exceptions import Retry
    from smtplib import SMTPException

    team.client.put(team.url, {**team.config, "personal_enabled": False}, format="json")
    task.send_daily_report.delay.side_effect = None
    task.dispatch_daily_reports()
    log = EmailNotificationLog.objects.get()
    task.card_connection.side_effect = SMTPException("temporary")
    with pytest.raises(Retry):
        task.send_daily_report(str(log.pk))
    assert not mailoutbox
    log.refresh_from_db()
    assert log.data.get("retrying") and not log.sent_at
    mocker.patch.object(task.timezone, "now", return_value=NOW + timedelta(minutes=2))
    task.dispatch_daily_reports()
    assert task.send_daily_report.delay.call_count == 1
    task.card_connection.side_effect = None
    task.send_daily_report(str(log.pk))
    task.send_daily_report(str(log.pk))
    log.refresh_from_db()
    assert log.sent_at and log.data["status"] == "sent"
    assert len(mailoutbox) == 1


def test_shared_card_keeps_employee_comments_and_time_separate(team, mailoutbox):
    issue = team.card("共同开发")
    IssueAssignee.objects.create(project=team.project, issue=issue, assignee=team.admin)
    for author, minutes, text in ((team.employee, 40, "排查工单"), (team.admin, 10, "验收记录")):
        DeliveryEntry.objects.create(issue=issue, author=author, kind="actual", day=DAY, minutes=minutes)
        IssueComment.objects.create(project=team.project, issue=issue, actor=author, comment_html=f"<p>{text}</p>")
    team.client.put(team.url, {**team.config, "summary_enabled": False}, format="json")
    task.dispatch_daily_reports()
    assert sorted(m.to[0] for m in mailoutbox) == sorted([team.employee.email, team.admin.email])
    prompts = [call.args[0] for call in team.summary.call_args_list]
    assert any("排查工单" in text and "40 分钟" in text and "验收记录" not in text for text in prompts)
    assert any("验收记录" in text and "10 分钟" in text and "排查工单" not in text for text in prompts)


def test_failed_and_skipped_report_logs_follow_mail_retention(team, settings):
    from plane.bgtasks.cleanup_task import delete_email_notification_logs

    cutoff = NOW - timedelta(days=settings.EMAIL_LOG_RETENTION_DAYS + 1)
    for processed_at in (cutoff, NOW, None):
        EmailNotificationLog.objects.create(
            entity="daily_report",
            entity_name="personal",
            receiver=team.employee,
            triggered_by=team.admin,
            processed_at=processed_at,
        )
    delete_email_notification_logs()
    assert set(EmailNotificationLog.all_objects.values_list("processed_at", flat=True)) == {NOW, None}


def test_repeating_task(team, mocker):
    from plane.bgtasks.card_plan_task import dispatch_card_plans
    from plane.db.models.issue import CardRun

    parent = team.card("日常")
    url = team.url.replace("daily-reports/", f"card-plans/{parent.id}/")
    data = {
        "starts": str(DAY),
        "ends": str(DAY),
        "frequency": "daily",
        "generate": "08:00",
        "deadline": "18:00",
        "target": 3,
    }
    assert team.client.put(url, data, format="json").status_code == 200
    assert team.client.put(url, {"category": "日常"}, format="json").status_code == 200
    dispatch_card_plans()
    dispatch_card_plans()
    run = CardRun.objects.get(plan_id=parent.id)
    assert run.issue.parent == parent and run.issue.card_plan.category == "日常"
    assert run.issue.assignees.filter(pk=team.employee.pk).exists()
    assert team.client.get(url).data["history"][0]["status"] == "逾期"
    assert team.client.put(url.replace(str(parent.pk), str(run.pk)), {"actual": 3}, format="json").status_code == 200
    assert team.client.get(url).data["history"][0]["actual"] == 3
    board = url.split(str(parent.id))[0]
    cards = team.client.get(board).data
    assert any(card["id"] == run.pk and team.employee.id in card["owners"] for card in cards)
    meta = team.client.get(board + "?appearance=1").data
    assert meta[str(parent.pk)] == {"category": "日常", "frequency": "daily", "run": False}
    assert meta[str(run.pk)]["run"] is True
    assert "当日已超时" in report_text(build_report(team.project, DAY))


def test_plan_calendar():
    from plane.bgtasks.card_plan_task import scheduled
    from datetime import date, time

    plan = SimpleNamespace(
        starts=date(2027, 1, 31), ends=date(2027, 4, 1), generate=time(8), skip=[], frequency="monthly"
    )
    now = datetime(2027, 2, 28, 8)
    assert scheduled(plan, now)
    assert not scheduled(plan, now.replace(hour=7))
    plan.frequency = "weekdays"
    assert not scheduled(plan, now)
    plan.frequency = "weekly"
    assert scheduled(plan, now)
    plan.skip = [now.date()]
    assert not scheduled(plan, now)
