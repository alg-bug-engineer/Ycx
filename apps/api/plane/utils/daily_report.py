# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Project and personal daily reports. All day boundaries follow the reminder clock."""

import json
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Exists, OuterRef, Prefetch, Q
from django.db.models.functions import Substr
from django.utils import timezone

from plane.db.models import Issue, IssueActivity, IssueAssignee, IssueComment, ProjectMember, WorkspaceMember
from plane.db.models.issue import DeliveryEntry
from plane.license.models import InstanceConfiguration
from plane.utils.issue_result import CLOSED_GROUPS, RESULT_SOURCE

REPORT_ZONE = ZoneInfo("Asia/Shanghai")
REPORT_CATEGORY = "PROJECT_DAILY_REPORTS"
REPORT_PREFIX = REPORT_CATEGORY + "_"
REPORT_TYPES = {"summary": "项目进度日报", "personal": "个人开发日报"}
STATE_NAMES = {
    "Backlog": "待规划",
    "Todo": "待办",
    "In Progress": "进行中",
    "Done": "已完成",
    "Cancelled": "已取消",
}


def report_settings(project_id):
    config = InstanceConfiguration.objects.filter(key=f"{REPORT_PREFIX}{project_id}").values_list("value", flat=True)
    value = config.first()
    return (
        json.loads(value)
        if value
        else {
            "summary_enabled": False,
            "summary_time": "20:00",
            "recipients": [],
            "personal_enabled": False,
            "personal_time": "19:00",
        }
    )


def report_members(project_id):
    active = WorkspaceMember.objects.filter(
        workspace__workspace_project__id=project_id, workspace__deleted_at=None, is_active=True, role__gte=15
    )
    return ProjectMember.objects.filter(
        project_id=project_id,
        project__archived_at=None,
        project__deleted_at=None,
        is_active=True,
        role__gte=15,
        member_id__in=active.values("member_id"),
        member__is_active=True,
        member__is_bot=False,
        member__email__isnull=False,
    ).exclude(member__email="")


def day_window(day):
    start = datetime.combine(day, time.min, tzinfo=REPORT_ZONE)
    return start, start + timedelta(days=1)


def personal_cards(project_id, day):
    """Open work through today, today's work and today's completed cards, irrespective of due date."""
    start, end = day_window(day)
    return Issue.issue_objects.filter(project_id=project_id, created_at__lt=end).filter(
        (~Q(state__group__in=CLOSED_GROUPS) & (Q(start_date=None) | Q(start_date__lte=day) | Q(state__group="started")))
        | Q(completed_at__gte=start, completed_at__lt=end)
        | Q(updated_at__gte=start, updated_at__lt=end)
        | Q(
            pk__in=IssueComment.objects.filter(project_id=project_id, created_at__gte=start, created_at__lt=end).values(
                "issue_id"
            )
        )
        | Q(
            pk__in=DeliveryEntry.objects.filter(issue__project_id=project_id, day=day, kind="actual").values("issue_id")
        )
    )


def personal_assignments(project_id, day):
    return IssueAssignee.objects.filter(
        project_id=project_id, issue_id__in=personal_cards(project_id, day).values("id")
    )


def report_issues(project, day, user_id):
    start, end = day_window(day)
    changes = (
        IssueActivity.objects.filter(
            project=project, created_at__gte=start, created_at__lt=end, field__in=["state", "target_date"]
        )
        .only("issue_id", "field", "old_value", "new_value")
        .order_by("created_at", "id")
    )
    comments = IssueComment.objects.filter(project=project, created_at__gte=start, created_at__lt=end)
    logs = DeliveryEntry.objects.filter(day=day, kind="actual", minutes__isnull=False)
    if user_id:
        ids = personal_assignments(project.id, day).filter(assignee_id=user_id).values("issue_id")
        issues = Issue.issue_objects.filter(project=project, id__in=ids).annotate(
            excerpt=Substr("description_stripped", 1, 350)
        )
        logs = logs.filter(author_id=user_id)
        comments = comments.filter(Q(actor_id=user_id) | Q(external_source=RESULT_SOURCE))
    else:
        issues = (
            Issue.issue_objects.filter(project=project, created_at__lt=end)
            .annotate(has_comments=Exists(comments.filter(issue_id=OuterRef("pk"))))
            .prefetch_related(
                Prefetch(
                    "issue_assignee",
                    queryset=IssueAssignee.objects.filter(project=project)
                    .select_related("assignee")
                    .only("issue_id", "assignee__display_name"),
                )
            )
        )
        comments = comments.filter(external_source=RESULT_SOURCE)
    # Limit comment text before it enters the worker. Never fetch embedded attachments or editor payloads.
    comments = (
        comments.only("issue_id", "external_source")
        .annotate(excerpt=Substr("comment_stripped", 1, 400))
        .order_by("-created_at")[:3]
    )
    return (
        issues.select_related("state", "card_run", "card_plan")
        .only(
            "card_run",
            "card_plan",
            "id",
            "name",
            "sequence_id",
            "state",
            "created_at",
            "updated_at",
            "completed_at",
            "target_date",
        )
        .prefetch_related(
            Prefetch("issue_activity", queryset=changes, to_attr="changes"),
            Prefetch("deliveryentry_set", queryset=logs, to_attr="hours_today"),
            Prefetch("issue_comments", queryset=comments, to_attr="notes"),
        )
        .order_by("target_date", "sequence_id")
    )


def postponed_days(changes):
    days = 0
    for event in changes:
        if event.field == "target_date" and event.old_value and event.new_value:
            try:
                days += max(0, (date.fromisoformat(event.new_value) - date.fromisoformat(event.old_value)).days)
            except ValueError:
                continue
    return days


def card_row(issue, project, day, personal):
    code = f"{project.identifier}-{issue.sequence_id}"
    base = (settings.WEB_URL or settings.APP_BASE_URL or "").rstrip("/")
    group = issue.state.group if issue.state else ""
    state = STATE_NAMES.get(issue.state.name, issue.state.name) if issue.state else "未设置状态"
    completed = timezone.localdate(issue.completed_at, REPORT_ZONE) if issue.completed_at else None
    due = issue.target_date
    open_card = group not in CLOSED_GROUPS
    late = max(0, (day - due).days) if open_card and due else 0
    finished_late = max(0, (completed - due).days) if group == "completed" and due and completed else 0
    created = timezone.localdate(issue.created_at, REPORT_ZONE) == day
    done = group == "completed" and completed == day
    postponed = postponed_days(issue.changes)
    changed = (
        bool(issue.changes or issue.notes or issue.hours_today or (not personal and issue.has_comments))
        or timezone.localdate(issue.updated_at, REPORT_ZONE) == day
    )
    minutes = sum(log.minutes for log in issue.hours_today) if issue.hours_today else None
    labels = []
    run = getattr(issue, "card_run", None)
    if run:
        labels.append(f"周期完成量 {run.actual}/{run.target} · {timezone.localtime(run.due, REPORT_ZONE):%H:%M} 截止")
        if open_card and timezone.now() > run.due and not late:
            labels.append("当日已超时")
        if done and issue.completed_at > run.due and not finished_late:
            labels.append("当日晚交")
    elif getattr(getattr(issue, "card_plan", None), "frequency", None):
        labels.append("周期父卡")
        late = finished_late = 0
    if created:
        labels.append("今日新增")
    if done:
        labels.append("今日完成")
    elif changed and not created:
        labels.append("今日有更新")
    if late:
        labels.append(f"逾期 {late} 天")
    if finished_late:
        labels.append(f"晚交 {finished_late} 天")
    if open_card and due == day:
        labels.append("今日到期")
    if postponed:
        labels.append(f"今日顺延 {postponed} 天")
    if minutes is not None:
        labels.append(f"今日登记 {minutes} 分钟")
    transitions = [e for e in issue.changes if e.field == "state" and e.old_value and e.new_value]
    if transitions:
        before = transitions[0].old_value
        labels.append(f"原状态 {STATE_NAMES.get(before, before)}")
    owners = "" if personal else "、".join(a.assignee.display_name for a in issue.issue_assignee.all()) or "未分配"
    result = next((c.excerpt for c in issue.notes if c.external_source == RESULT_SOURCE), "")
    return {
        "code": code,
        "url": f"{base}/{project.workspace.slug}/browse/{code}",
        "title": issue.name,
        "owners": owners,
        "state": state,
        "group": group,
        "due": str(due or "未设置"),
        "labels": " · ".join(labels),
        "hour_late": "当日已超时" in labels,
        "hour_done_late": "当日晚交" in labels,
        "result": result,
        "created": created,
        "done": done,
        "changed": changed,
        "late": late,
        "finished_late": finished_late,
        "postponed": postponed,
        "minutes": minutes,
        "description": issue.excerpt if personal else None,
        "notes": [c.excerpt for c in issue.notes] if personal else [],
    }


def build_report(project, day, user_id=None):
    cards = [card_row(issue, project, day, bool(user_id)) for issue in report_issues(project, day, user_id)]
    cards.sort(key=lambda c: (-c["late"], not c["done"], not c["changed"], c["group"] in CLOSED_GROUPS))
    minutes = [c["minutes"] for c in cards if c["minutes"] is not None]
    stats = [
        f"共 {len(cards)} 张",
        f"未完成 {sum(c['group'] not in CLOSED_GROUPS for c in cards)}",
        f"进行中 {sum(c['group'] == 'started' for c in cards)}",
        f"已完成 {sum(c['group'] == 'completed' for c in cards)}",
        f"已取消 {sum(c['group'] == 'cancelled' for c in cards)}",
    ]
    progress = [
        f"今日新增 {sum(c['created'] for c in cards)}",
        f"已有卡片更新 {sum(c['changed'] and not c['created'] for c in cards)}",
        f"今日完成 {sum(c['done'] for c in cards)}",
        f"其中晚交 {sum(c['done'] and c['finished_late'] > 0 for c in cards)}",
        f"当前逾期 {sum(c['late'] > 0 for c in cards)} 张（合计 {sum(c['late'] for c in cards)} 天）",
        f"当日超时 {sum(c['hour_late'] for c in cards)} 张，小时级晚交 {sum(c['hour_done_late'] for c in cards)} 张",
        f"今日顺延 {sum(c['postponed'] > 0 for c in cards)} 张（合计 {sum(c['postponed'] for c in cards)} 天）",
        f"今日登记工时 {sum(minutes)} 分钟" if minutes else "今日无工时记录",
    ]
    return {
        "project": project.name,
        "kind": REPORT_TYPES["personal" if user_id else "summary"],
        "day": day.isoformat(),
        "stats": " · ".join(stats),
        "progress": " · ".join(progress),
        "cards": cards,
    }


def ai_facts(report):
    # Only personal card content and factual metrics. Keep full counts even if individual notes do not fit.
    facts = [report["day"], report["stats"], report["progress"]]
    budget = 23500
    for card in report["cards"]:
        row = {k: card[k] for k in ("code", "title", "state", "group", "due", "labels", "description", "notes")}
        line = json.dumps(row, ensure_ascii=False)
        if len(line) + 1 > budget:
            facts.append("以下部分卡片因篇幅限制省略，统计数字覆盖全部卡片。")
            break
        budget -= len(line) + 1
        facts.append(line)
    return "\n".join(facts)


def report_text(report):
    lines = [
        f"{report['project']} · {report['kind']} · {report['day']}（北京时间）",
        report["stats"],
        report["progress"],
    ]
    if report.get("summary"):
        lines.extend(["", "AI 总结（请核对卡片明细）", report["summary"]])
    elif report.get("fallback"):
        lines.extend(["", "AI 暂不可用，以下为系统根据卡片记录整理的日报。"])
    for card in report["cards"]:
        lines.extend(
            [
                "",
                f"{card['code']} {card['title']}",
                " · ".join(filter(None, (card["state"], card["owners"], f"截止 {card['due']}", card["labels"]))),
            ]
        )
        if card["result"]:
            lines.append(card["result"])
        lines.append(card["url"])
    return "\n".join(lines)
