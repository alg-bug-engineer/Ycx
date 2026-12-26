# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import json
import os
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient

from plane.db.models import (
    APIToken,
    Issue,
    Page,
    Project,
    ProjectMember,
    ProjectPage,
    State,
    User,
    WikiApplicationVersion,
    Workspace,
    WorkspaceMember,
)
from plane.utils import llm

pytestmark = [pytest.mark.unit, pytest.mark.django_db]


@pytest.fixture
def wiki(workspace, create_user):
    project = Project.objects.create(workspace=workspace, name="团队 Wiki", identifier="WIKI", page_view=True)
    ProjectMember.objects.create(workspace=workspace, project=project, member=create_user, role=20)
    return project


@pytest.fixture
def base(wiki):
    return f"/api/v1/workspaces/{wiki.workspace.slug}/wiki-apps/"


@pytest.fixture
def member(wiki):
    user = User.objects.create(email="wiki-reader@example.test", username="wiki-reader")
    WorkspaceMember.objects.create(workspace=wiki.workspace, member=user, role=15)
    ProjectMember.objects.create(workspace=wiki.workspace, project=wiki, member=user, role=15)
    return user


@pytest.fixture
def reader(member):
    client = APIClient()
    client.force_login(member)
    return client


@pytest.fixture(autouse=True)
def completion(mocker):
    mocker.patch.object(llm, "get_llm_config", return_value=mocker.Mock(provider="openai"))
    return mocker.patch.object(llm, "chat_completion", return_value='{"sentences":[1]}')


def package(*, term="l-ptwo", title="即将超温", text="P2 级。", app_id=None):
    terms = [
        {
            "id": term,
            "title": title,
            "paths": ["机房研判-探头上报"],
            "aliases": ["P2"],
            "cat": "link",
            "definition": text,
        }
    ]
    payload = json.dumps({"terms": terms}, ensure_ascii=False)
    content = BytesIO()
    with ZipFile(content, "w") as archive:
        archive.writestr("dispatch/index.html", f"<title>指挥调度</title><script>const B={payload};</script>")
    data = {"file": SimpleUploadedFile("dispatch.zip", content.getvalue(), content_type="application/zip")}
    if app_id:
        data["app_id"] = app_id
    return data


def preview(client, base, **kwargs):
    response = client.post(base + "preview/", package(**kwargs), format="multipart")
    assert response.status_code == 201, response.content[:300]
    return response.json()


def publish(client, base, draft, *, private=False, expected=200):
    data = {"title": "指挥调度", "version": draft["version"], "is_private": private}
    response = client.post(base + "publish/", data, format="json")
    assert response.status_code == expected, response.content[:300]
    return response.json()


def ask(client, base, question="探头上报的即将超温是什么级别", **kwargs):
    return client.post(base + "ask/", {"question": question, **kwargs}, format="json")


def test_preview_release_search_answer_and_open_term(base, api_key_client, reader, completion, settings):
    settings.WIKI_PREVIEW_ORIGIN = "https://isolated.example.test"
    assert APIClient().get(base).status_code in (401, 403)
    draft = preview(api_key_client, base)
    assert draft["term_count"] == draft["path_count"] == 1
    assert "html" not in draft and "source" not in draft
    draft_url = f"{base}drafts/{draft['version']}/"
    app_url = f"{base}{draft['id']}/"
    assert api_key_client.get(base).json() == []
    assert api_key_client.get(app_url).status_code == 404
    assert api_key_client.get(draft_url).json()["preview_origin"] == settings.WIKI_PREVIEW_ORIGIN
    assert reader.get(draft_url).status_code == 404
    publish(reader, base, draft, expected=404)
    assert ask(api_key_client, base).json()["status"] == "empty"
    completion.assert_not_called()

    current = publish(api_key_client, base, draft)
    assert current["can_edit"] and current["id"] == draft["id"]
    assert api_key_client.get(draft_url).status_code == 404
    assert reader.get(base).json() == [{**current, "can_edit": False}]
    assert reader.post(base + "preview/", package(app_id=current["id"]), format="multipart").status_code == 404
    search = ask(reader, base, generate=False).json()
    assert search["status"] == "search"
    completion.assert_not_called()
    answer = ask(reader, base).json()
    assert answer["status"] == "answered"
    assert answer["answer"] == "P2 级。 [1]"
    assert answer["citations"] == search["citations"]
    citation = answer["citations"][0]
    assert citation["app_id"] == draft["id"] and citation["version"] == current["version"]
    assert citation["term_id"] == "l-ptwo"
    detail = reader.get(app_url, {"term": citation["term_id"]})
    assert detail["Cache-Control"] == "private, no-store"
    assert detail["X-Content-Type-Options"] == "nosniff"
    assert detail["Content-Type"].startswith("application/json")
    assert detail.json()["anchor"] == "view=link&id=l-ptwo"
    assert "P2 级。" in detail.json()["html"]


def test_private_application_not_discoverable_or_republished_publicly(base, session_client, reader, completion):
    current = publish(session_client, base, preview(session_client, base), private=True)
    assert reader.get(base).json() == []
    assert reader.get(f"{base}{current['id']}/").status_code == 404
    assert ask(reader, base).json()["citations"] == []
    completion.assert_not_called()
    draft = preview(session_client, base, app_id=current["id"])
    assert draft["is_private"]
    publish(session_client, base, draft, private=False, expected=403)
    assert session_client.get(base).json() == [current]


def test_failed_update_stale_preview_and_removed_term(base, session_client, reader):
    original = publish(session_client, base, preview(session_client, base))
    app_id = original["id"]
    url = f"{base}{app_id}/"
    link = url + "?term=l-ptwo"
    invalid = {"app_id": app_id, "file": SimpleUploadedFile("bad.zip", b"not a ZIP archive")}
    assert session_client.post(base + "preview/", invalid, format="multipart").status_code == 400
    assert reader.get(link).json()["version"] == original["version"]

    stale = preview(session_client, base, app_id=app_id, text="过时草稿")
    newer = preview(session_client, base, app_id=app_id, title="即将超温（新版）", text="正式修订")
    assert reader.get(link).json()["version"] == original["version"]
    publish(session_client, base, newer)
    publish(session_client, base, stale, expected=409)
    assert reader.get(link).json()["version"] == newer["version"]
    citation = ask(reader, base, generate=False).json()["citations"][0]
    assert citation["term_title"] == "即将超温（新版）"
    assert citation["excerpt"] == "正式修订"

    replacement = preview(session_client, base, app_id=app_id, term="replaced")
    publish(session_client, base, replacement)
    assert reader.get(link).status_code == 404
    assert reader.get(url).json()["id"] == app_id
    assert reader.get(url + "?term=replaced").json()["anchor"] == "view=link&id=replaced"
    assert WikiApplicationVersion.objects.filter(app_id=app_id, current=True).count() == 1


def test_expired_preview_cannot_be_read_or_published(base, session_client):
    draft = preview(session_client, base)
    WikiApplicationVersion.objects.filter(pk=draft["version"]).update(created_at=timezone.now() - timedelta(hours=1))
    assert session_client.get(f"{base}drafts/{draft['version']}/").status_code == 404
    publish(session_client, base, draft, expected=404)
    assert session_client.get(base).json() == []


def test_guest_project_and_workspace_revocation(wiki, base, member, session_client, reader, completion):
    release = publish(session_client, base, preview(session_client, base))
    url = f"{base}{release['id']}/"
    membership = ProjectMember.objects.filter(project=wiki, member=member)
    membership.update(role=5)
    assert reader.get(base).json() == []
    assert reader.get(url).status_code == 404
    assert reader.post(base + "preview/", package(), format="multipart").status_code == 403
    assert ask(reader, base).json()["citations"] == []
    membership.update(is_active=False)
    assert reader.get(url).status_code == 404
    assert ask(reader, base).status_code == 404
    membership.update(role=15, is_active=True)
    assert reader.get(url).status_code == 200
    WorkspaceMember.objects.filter(workspace=wiki.workspace, member=member).update(is_active=False)
    assert reader.get(url).status_code == 403
    assert ask(reader, base).status_code == 403
    completion.assert_not_called()


def test_scoped_token_of_same_owner_cannot_access_another_workspace(base, create_user):
    other = Workspace.objects.create(slug="other-wiki", name="Other", owner=create_user)
    token = APIToken.objects.create(user=create_user, workspace=other)
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=token.token)
    assert client.get(base).status_code == 403
    assert ask(client, base).status_code == 403


def test_ask_only_includes_readable_wiki_pages_and_rechecks_visibility(wiki, base, create_user, reader, completion):
    def page(content, **extra):
        item = Page.objects.create(
            workspace=wiki.workspace,
            owned_by=create_user,
            name="巡检说明",
            description_html=f"<p>{content}</p>",
            **extra,
        )
        ProjectPage.objects.create(project=wiki, page=item, workspace=wiki.workspace)
        return item

    public = page("公开的巡检依据。")
    page("非公开资料。", access=Page.PRIVATE_ACCESS)
    page("已归档资料。", archived_at=timezone.localdate())
    hits = ask(reader, base, "巡检说明", generate=False).json()["citations"]
    assert [(item["kind"], item["page_id"]) for item in hits] == [("page", str(public.pk))]

    def restrict_page(config, messages):
        assert "非公开资料" not in messages[1]["content"] and "已归档资料" not in messages[1]["content"]
        Page.objects.filter(pk=public.pk).update(access=Page.PRIVATE_ACCESS)
        return '{"sentences":[1]}'

    completion.side_effect = restrict_page
    result = ask(reader, base, "巡检说明")
    assert result.status_code == 409
    assert "巡检依据" not in result.content.decode()
    assert ask(reader, base, "巡检说明").json()["status"] == "empty"


def test_ask_issue_requires_explicit_selection_and_current_project_access(
    workspace, create_user, member, base, reader, completion
):
    project = Project.objects.create(workspace=workspace, name="工程", identifier="DEM")
    state = State.objects.create(name="Todo", project=project, workspace=workspace, group="backlog", default=True)
    issue = Issue(
        project=project, workspace=workspace, name="告警核验", state=state, description_html="<p>核验前后五分钟。</p>"
    )
    issue.save(created_by_id=create_user.id)
    question = f"DEM-{issue.sequence_id} 如何核验？"
    args = {"question": question, "issue_id": str(issue.pk)}
    assert ask(reader, base, **args).status_code == 404
    membership = ProjectMember.objects.create(workspace=workspace, project=project, member=member, role=5)
    assert ask(reader, base, **args).status_code == 404
    ProjectMember.objects.filter(pk=membership.pk).update(role=15)
    assert ask(reader, base, question, scope="wiki").json()["status"] == "empty"
    completion.assert_not_called()
    result = ask(reader, base, **args).json()
    assert result["status"] == "answered"
    assert result["citations"][0]["kind"] == "issue"
    assert result["citations"][0]["page_id"] == str(issue.pk)
    assert "前后五分钟" in result["answer"]

    def revoke_during_generation(config, messages):
        ProjectMember.objects.filter(pk=membership.pk).update(is_active=False)
        return '{"sentences":[1]}'

    completion.side_effect = revoke_during_generation
    denied = ask(reader, base, **args)
    assert denied.status_code == 404
    assert "前后五分钟" not in denied.content.decode()
    assert ask(reader, base, **args).status_code == 404
    assert completion.call_count == 2


def test_upload_exception_is_scoped_to_wiki_preview(base, settings, session_client):
    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

    def large():
        return {"file": SimpleUploadedFile("book.html", b"<h1>Book</h1>" + b" " * (6 * 1024 * 1024))}

    for endpoint in ("ask/", "publish/", "nested/wiki-apps/preview/"):
        assert session_client.post(base + endpoint, large(), format="multipart").status_code == 413
    response = session_client.post(base + "preview/", large(), format="multipart")
    assert response.status_code == 201, response.content[:200]


def test_import_rechecks_role_after_parsing(base, wiki, member, reader, mocker):
    from plane.api.views import wiki_apps

    parse = wiki_apps.parse_package

    def downgrade(name, raw):
        parsed = parse(name, raw)
        ProjectMember.objects.filter(project=wiki, member=member).update(role=5)
        return parsed

    mocker.patch.object(wiki_apps, "parse_package", side_effect=downgrade)
    assert reader.post(base + "preview/", package(), format="multipart").status_code == 403
    assert not WikiApplicationVersion.objects.filter(project=wiki).exists()


def test_token_audit_retains_status_but_omits_questions_and_private_html(base, api_key_client, mocker):
    audit = mocker.patch("plane.middleware.logger.process_logs.delay")
    release = publish(api_key_client, base, preview(api_key_client, base), private=True)
    assert ask(api_key_client, base).status_code == 200
    assert api_key_client.get(f"{base}{release['id']}/?term=l-ptwo").status_code == 200
    events = [call.kwargs["log_data"] for call in audit.call_args_list]
    assert [event["response_code"] for event in events] == [201, 200, 200, 200]
    for event in events:
        assert event["body"] is None
        assert event["response_body"] is None
        assert event["query_params"] == ""


@pytest.mark.skipif(not os.getenv("WIKI_TEST_DISPATCH_ZIP"), reason="Optional local dispatch-wiki release fixture")
def test_dispatch_release_fixture(base, session_client, reader, completion):
    """Exercise the original release without committing the package or sending it to a provider."""
    archive = Path(os.environ["WIKI_TEST_DISPATCH_ZIP"])
    upload = SimpleUploadedFile("dispatch-wiki.zip", archive.read_bytes(), content_type="application/zip")
    response = session_client.post(base + "preview/", {"file": upload}, format="multipart")
    assert response.status_code == 201
    draft = response.json()
    assert (draft["entry"], draft["term_count"], draft["path_count"]) == ("dispatch-wiki/index.html", 564, 1358)
    assert not draft["warnings"]
    app = publish(session_client, base, draft)
    choices = ask(reader, base, os.environ["WIKI_TEST_AMBIGUOUS_QUERY"]).json()
    assert choices["status"] == "ambiguous"
    assert {hit["term_id"] for hit in choices["citations"]} == {"l-imminent", "l-ptwo", "l-bn-soon"}
    completion.assert_not_called()
    answer = ask(reader, base, os.environ["WIKI_TEST_SPECIFIC_QUERY"]).json()
    assert "P2" in answer["answer"] and answer["citations"][0]["term_id"] == "l-ptwo"
    link = f"{base}{app['id']}/?term=l-ptwo"
    assert reader.get(link).json()["anchor"] == "view=link&id=l-ptwo"
    completion.return_value = None
    fallback = ask(
        reader, base, os.environ["WIKI_TEST_RULE_QUERY"]
    ).json()
    assert fallback["status"] == "unavailable"
    assert [hit["term_id"] for hit in fallback["citations"]] == ["l-ptwo"]
    assert os.environ["WIKI_TEST_RULE_EXCERPT"] in fallback["citations"][0]["excerpt"]


@pytest.fixture
def business(workspace, create_user, member):
    project = Project.objects.create(workspace=workspace, name="演示项目", identifier="DEM")
    ProjectMember.objects.create(workspace=workspace, project=project, member=member, role=15)
    state = State.objects.create(
        name="In Progress", project=project, workspace=workspace, group="started", default=True
    )
    issue = Issue(
        project=project,
        workspace=workspace,
        name="超温告警核验",
        state=state,
        description_html="<p>人工视频核验为前后各 5 分钟。</p>",
    )
    issue.save(created_by_id=create_user.id)
    Issue.objects.filter(pk=issue.pk).update(sequence_id=28)
    return issue


def _comment(issue, text, closure=False):
    from plane.db.models import IssueComment
    from plane.utils.issue_result import RESULT_SOURCE

    return IssueComment.objects.create(
        project=issue.project,
        workspace=issue.workspace,
        issue=issue,
        actor_id=issue.created_by_id,
        external_source=RESULT_SOURCE if closure else None,
        comment_html=f"<p>{text}</p>",
    )


def test_wiki_and_business_sources_preserve_independent_windows(wiki, base, create_user, business, reader, completion):
    item = Page.objects.create(
        workspace=wiki.workspace,
        owned_by=create_user,
        name="视频核验",
        description_html="""<h2>超温复核</h2>
        <table><tr><th>类型</th><th>窗口</th></tr>
        <tr><td>自动轨迹复核</td><td>最近 30 秒</td></tr></table>""",
    )
    ProjectPage.objects.create(project=wiki, page=item, workspace=wiki.workspace)
    question = "DEM-28 人工视频核验和自动轨迹复核分别要多久？"
    answer = ask(reader, base, question).json()
    assert "前后各 5 分钟" in answer["answer"] and "最近 30 秒" in answer["answer"]
    task, row = answer["citations"]
    assert task["issue_key"] == "DEM-28" and task["page_id"] == str(business.pk)
    assert row["source_id"] == str(item.pk) and row["anchor"].startswith("wiki-block-2-")
    assert "窗口" in row["excerpt"] and row["path"] == "超温复核"
    assert row["source_time"] == item.updated_at.isoformat()
    completion.reset_mock()
    only_wiki = ask(reader, base, question, scope="wiki", issue_id=str(business.pk)).json()
    assert "5 分钟" not in str(only_wiki) and "演示项目" not in str(only_wiki)
    assert all(hit["kind"] == "page" for hit in only_wiki["citations"])
    assert "无法" in only_wiki["answer"]
    completion.assert_not_called()
    only_project = ask(reader, base, question, scope="project").json()
    assert "5 分钟" in only_project["answer"] and "30 秒" not in str(only_project)
    assert "未找到自动" in only_project["answer"]
    assert ask(reader, base, question, scope="project", project_id=str(wiki.pk)).json()["status"] == "empty"
    assert ask(reader, base, question, scope="invalid").status_code == 400


def test_business_only_respects_context_guests_and_deleted_sources(base, business, reader, member, completion):
    from plane.db.models import IssueComment

    question = "DEM-28 评论里的核验补充是什么？"
    first = ask(reader, base, "仅评论可见的金丝雀", generate=False).json()
    assert first["status"] == "empty"
    comment = _comment(business, "仅评论可见的金丝雀。")
    latest = ask(reader, base, question, generate=False).json()["citations"][0]
    assert latest["source_type"] == "comment" and latest["source_id"] == str(comment.pk)
    assert latest["source_time"] == comment.created_at.isoformat()
    assert latest["page_id"] == str(business.pk)
    completion.assert_not_called()

    def delete_during_generation(config, messages):
        assert "金丝雀" in messages[1]["content"]
        IssueComment.objects.filter(pk=comment.pk).delete()
        return '{"sentences":[1]}'

    completion.side_effect = delete_during_generation
    denied = ask(reader, base, question)
    assert denied.status_code == 409
    assert "金丝雀" not in denied.content.decode()
    assert ask(reader, base, "金丝雀", generate=False).json()["status"] == "empty"
    completion.side_effect = None
    _comment(business, "仅评论可见的金丝雀。")
    ProjectMember.objects.filter(project=business.project, member=member).update(role=5)
    assert ask(reader, base, "DEM-28").json()["status"] == "empty"
    assert ask(reader, base, "金丝雀").json()["status"] == "empty"
    completion.assert_called_once()


def test_progress_closures_reopening_and_production_evidence(base, business, reader):
    from plane.db.models import IssueActivity

    def move(group, name):
        state = State.objects.create(project=business.project, workspace=business.workspace, name=name, group=group)
        Issue.objects.filter(pk=business.pk).update(
            state=state, completed_at=timezone.now() if group == "completed" else None
        )

    move("completed", "Done")
    delivered = _comment(business, "交付插件压缩包，计划下周上线。", closure=True)
    answer = ask(reader, base, "DEM-28 交付结果是什么？").json()
    assert "已完成" in answer["answer"] and "插件压缩包" in answer["answer"]
    assert answer["citations"][1]["source_id"] == str(delivered.pk)
    assert "未找到可核实的上线记录" in ask(reader, base, "DEM-28 上线了吗？").json()["answer"]
    move("started", "Reopened")
    event = IssueActivity.objects.create(
        project=business.project,
        workspace=business.workspace,
        issue=business,
        field="state",
        old_value="Done",
        new_value="Reopened",
    )
    reopened = ask(reader, base, "DEM-28 现在完成了吗？").json()
    assert "进行中" in reopened["answer"] and "插件压缩包" not in str(reopened)
    assert reopened["citations"][1]["source_id"] == str(event.pk)
    assert "历史关单" in reopened["answer"]
    move("cancelled", "Cancelled")
    _comment(business, "计划取消", closure=True)
    cancelled = ask(reader, base, "DEM-28 交付了吗？").json()
    assert "已取消" in cancelled["answer"] and "不能作为交付证明" in cancelled["answer"]
    assert "插件压缩包" not in str(cancelled)
    assert cancelled["citations"][1]["source_label"] == "取消说明"


def test_worklog_and_report_require_membership_and_actual_report_text(base, business, reader, member, create_user):
    from plane.db.models import EmailNotificationLog
    from plane.db.models.issue import DeliveryEntry

    entry = DeliveryEntry.objects.create(
        issue=business, author=member, day=timezone.localdate(), minutes=135, kind="actual"
    )
    hit = ask(reader, base, "DEM-28 实际工时", generate=False).json()["citations"][0]
    assert hit["source_id"] == str(entry.pk) and "135 分钟" in hit["excerpt"]
    sent = timezone.now()

    def log(receiver, **data):
        return EmailNotificationLog.objects.create(
            receiver=receiver,
            triggered_by=receiver,
            entity_identifier=business.project_id,
            entity="daily_report",
            entity_name="personal",
            sent_at=sent,
            data={"day": "2026-12-08", "status": "sent", **data},
        )

    log(member)
    log(create_user, report_text="其他收件人的内容")
    query = "个人开发日报"
    missing = ask(reader, base, query).json()
    assert missing["status"] == "empty" and "日报正文" in missing["answer"]
    own = log(member, report_text="本人日报正文。")
    result = ask(reader, base, query).json()
    assert result["citations"][0]["source_id"] == str(own.pk)
    assert "本人日报正文" in result["answer"] and "其他收件人" not in str(result)
    Project.objects.filter(pk=business.project_id).update(guest_view_all_features=True)
    ProjectMember.objects.filter(project=business.project, member=member).update(role=5)
    assert ask(reader, base, query).json()["status"] == "empty"
    assert "135 分钟" not in str(ask(reader, base, "DEM-28 实际工时", generate=False).json())


def test_home_separates_current_assignee_visits_and_publications(
    base, wiki, business, session_client, create_user, reader, member, completion
):
    from plane.db.models import IssueAssignee, UserRecentVisit

    home = base + "home/"
    assert reader.get(home).json() == {"assigned": [], "recent": [], "updates": []}
    IssueAssignee.objects.create(issue=business, project=business.project, workspace=wiki.workspace, assignee=member)
    page = Page.objects.create(workspace=wiki.workspace, owned_by=create_user, name="阅读记录")
    link = ProjectPage.objects.create(project=wiki, page=page, workspace=wiki.workspace)
    UserRecentVisit.objects.create(
        user=member, workspace=wiki.workspace, project=wiki, entity_name="page", entity_identifier=page.pk
    )
    draft = preview(session_client, base)
    assert session_client.get(f"{base}drafts/{draft['version']}/").status_code == 200
    assert not session_client.get(home).json()["recent"]
    current = publish(session_client, base, draft)
    app = f"{base}{current['id']}/"
    assert reader.get(app + "?term=missing").status_code == 404
    assert reader.get(app + "?track_visit=false").status_code == 200
    before = reader.get(home)
    assert before["Cache-Control"] == "private, no-store"
    assert [item["id"] for item in before.json()["updates"]] == [current["id"], str(page.pk)]
    assert [item["id"] for item in before.json()["recent"]] == [str(page.pk)]
    assert before.json()["assigned"][0]["issue_key"] == "DEM-28"
    assert session_client.get(home).json()["assigned"] == []
    assert reader.get(app).status_code == 200
    assert reader.get(app).status_code == 200
    after = reader.get(home).json()
    assert [item["id"] for item in after["recent"]] == [current["id"], str(page.pk)]
    assert all(item["visited_at"] for item in after["recent"])
    assert after["updates"] == before.json()["updates"]
    assert session_client.get(home).json()["recent"] == []
    newer = publish(session_client, base, preview(session_client, base, app_id=current["id"]))
    recent = reader.get(home).json()["recent"][0]
    assert recent["id"] == current["id"] and recent["updated_at"] == newer["updated_at"]
    assert recent["visited_at"] == after["recent"][0]["visited_at"]
    ProjectPage.objects.filter(pk=link.pk).delete()
    ProjectMember.objects.filter(project=business.project, member=member).update(is_active=False)
    ProjectMember.objects.filter(project=wiki, member=member).update(role=5)
    assert reader.get(home).json() == {"assigned": [], "recent": [], "updates": []}
    completion.assert_not_called()


def test_home_hides_archived_private_and_other_users_visits(base, wiki, reader, member, session_client, create_user):
    from plane.db.models import UserRecentVisit

    home = base + "home/"
    for i in range(8):
        page = Page.objects.create(
            workspace=wiki.workspace,
            owned_by=create_user,
            name=f"知识更新{i}",
            archived_at=timezone.localdate() if i == 7 else None,
        )
        ProjectPage.objects.create(project=wiki, page=page, workspace=wiki.workspace)
        UserRecentVisit.objects.create(
            user=member, workspace=wiki.workspace, project=wiki, entity_name="page", entity_identifier=page.pk
        )
    private = publish(session_client, base, preview(session_client, base), private=True)
    assert session_client.get(f"{base}{private['id']}/").status_code == 200
    result = reader.get(home).json()
    assert len(result["updates"]) == len(result["recent"]) == 6
    assert all(hit["kind"] == "page" and hit["title"] != "知识更新7" for hit in result["updates"] + result["recent"])
    assert len(session_client.get(home).json()["recent"]) == 1
    Page.objects.filter(workspace=wiki.workspace).update(access=Page.PRIVATE_ACCESS)
    assert reader.get(home).json() == {"assigned": [], "updates": [], "recent": []}


def test_duplicate_titles_need_a_key_and_card_context_keeps_its_own_comments(
    base, business, reader, member, completion
):
    other = Issue(
        project=business.project,
        workspace=business.workspace,
        state=business.state,
        name=business.name,
        description_html="<p>另一张卡片的秘密阈值。</p>",
    )
    other.save(created_by_id=member.pk)
    _comment(other, "错误的引用来源。")
    _comment(business, "本人指定的评论。")
    ambiguous = ask(reader, base, business.name).json()
    assert ambiguous["status"] == "ambiguous"
    assert {row["page_id"] for row in ambiguous["citations"]} == {str(other.id), str(business.id)}
    completion.assert_not_called()
    specified = ask(reader, base, "这张卡的评论是什么", issue_id=str(business.pk)).json()
    assert specified["citations"][0]["source_type"] == "comment" and "本人指定" in specified["answer"]
    assert "错误的引用" not in completion.call_args.args[1][1]["content"]
    assert "秘密阈值" not in completion.call_args.args[1][1]["content"]


def test_live_access_revocation_and_reported_release_do_not_escape_their_scope(
    base, business, reader, member, completion
):
    comment = _comment(business, "生产环境部署成功。")
    released = ask(reader, base, "DEM-28 是否上线？").json()
    assert released["citations"][0]["source_id"] == str(comment.pk)
    assert "实际发布情况仍需核实" in released["answer"]
    _comment(business, "已回滚。")
    assert "已回滚" in ask(reader, base, "DEM-28 是否上线？").json()["answer"]
    completion.assert_not_called()

    def revoke(config, messages):
        ProjectMember.objects.filter(member=member, project=business.project).update(is_active=False)
        return '{"sentences":[1]}'

    completion.side_effect = revoke
    result = ask(reader, base, "DEM-28 如何核验？")
    assert result.status_code == 409 and "前后各 5 分钟" not in result.content.decode()
    assert ask(reader, base, "DEM-28 如何核验？").json()["status"] == "empty"
    completion.assert_called_once()


def test_card_state_activity_and_scope_follow_current_visibility(base, business, reader):
    from plane.db.models import IssueActivity

    event = IssueActivity.objects.create(
        project=business.project,
        workspace=business.workspace,
        issue=business,
        field="target_date",
        old_value="2026-11-01",
        new_value="2026-11-03",
    )
    result = ask(reader, base, "Dem - 28 截止日期如何变更？").json()
    assert result["citations"][0]["source_type"] == "activity"
    assert result["citations"][0]["source_id"] == str(event.pk)
    assert "2026-11-03" in result["answer"]
    Issue.objects.filter(pk=business.pk).update(archived_at=timezone.localdate())
    assert ask(reader, base, "DEM-28").json()["status"] == "empty"
    Issue.objects.filter(pk=business.pk).update(archived_at=None, is_draft=True)
    assert ask(reader, base, "DEM-28").json()["status"] == "empty"
    Issue.objects.filter(pk=business.pk).update(is_draft=False)
    Project.objects.filter(pk=business.project_id).update(archived_at=timezone.now())
    assert ask(reader, base, "DEM-28").json()["status"] == "empty"


def test_workspace_downgrade_revokes_preview_even_if_project_role_lags(base, reader, member):
    draft = preview(reader, base)
    link = f"{base}drafts/{draft['version']}/"
    assert reader.get(link).status_code == 200
    WorkspaceMember.objects.filter(member=member).update(role=5)
    assert reader.get(link).status_code == 403
    publish(reader, base, draft, expected=403)
    assert not reader.get(base).json()


def test_many_irrelevant_changes_cannot_hide_the_wiki_interval(base, wiki, business, create_user, reader, completion):
    item = Page.objects.create(
        workspace=wiki.workspace,
        owned_by=create_user,
        name="轨迹窗口",
        description_html="<p>自动轨迹复核为最近 30 秒。</p>",
    )
    ProjectPage.objects.create(project=wiki, page=item, workspace=wiki.workspace)
    for i in range(8):
        _comment(business, f"普通讨论 {i}。")
    answer = ask(reader, base, "DEM-28 人工视频核验与自动轨迹复核分别多久？").json()
    assert {hit["source_type"] for hit in answer["citations"]} == {"issue", "page"}
    assert "最近 30 秒" in answer["answer"] and "前后各 5 分钟" in answer["answer"]
    only_auto = ask(reader, base, "DEM-28 自动轨迹复核多久？", scope="project").json()
    assert only_auto["status"] == "search" and "5 分钟" not in only_auto["answer"]


@pytest.mark.skipif(not os.getenv("WIKI_TEST_DISPATCH_ZIP"), reason="Optional local dispatch-wiki release fixture")
def test_dispatch_release_with_project_and_manual(
    wiki, base, session_client, create_user, business, reader, completion
):
    archive = Path(os.environ["WIKI_TEST_DISPATCH_ZIP"])
    upload = SimpleUploadedFile("dispatch-wiki.zip", archive.read_bytes(), content_type="application/zip")
    draft = session_client.post(base + "preview/", {"file": upload}, format="multipart")
    assert draft.status_code == 201
    publish(session_client, base, draft.json())
    page = Page.objects.create(
        workspace=wiki.workspace,
        owned_by=create_user,
        name="示例监控 · 67 项指标速查",
        description_html="<h2>视频复核</h2><p>机柜超温的自动轨迹复核使用最近 30 秒的视频。</p>",
    )
    ProjectPage.objects.create(project=wiki, page=page, workspace=wiki.workspace)
    q = "机柜超温的人工视频核验和自动轨迹复核分别需要多久？"
    combined = ask(reader, base, q).json()
    assert combined["status"] == "answered"
    assert "前后各 5 分钟" in combined["answer"] and "最近 30 秒" in combined["answer"]
    assert {hit["source_id"] for hit in combined["citations"]} == {str(page.pk), str(business.pk)}
    limited = ask(reader, base, q, scope="wiki").json()
    assert "最近 30 秒" in limited["answer"] and "未找到人工" in limited["answer"]
    assert all(hit["kind"] == "page" for hit in limited["citations"])
    Page.objects.filter(pk=page.pk).update(archived_at=timezone.now())
    absent = ask(reader, base, q).json()
    assert "未找到自动" in absent["answer"] and "55 秒" not in absent["answer"]
