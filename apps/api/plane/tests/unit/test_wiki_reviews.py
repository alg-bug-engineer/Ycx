# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from base64 import b64encode
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from plane.bgtasks.wiki_review_task import refresh_wiki_review
from plane.db.models import (
    Issue,
    IssueComment,
    Page,
    PageVersion,
    Project,
    ProjectMember,
    ProjectPage,
    State,
    User,
    WikiApplicationVersion,
    WikiReview,
    WorkspaceMember,
)
from plane.utils import llm
from plane.utils.issue_result import RESULT_SOURCE

pytestmark = [pytest.mark.unit, pytest.mark.django_db]


@pytest.fixture(autouse=True)
def completion(settings, mocker):
    settings.WIKI_MAINTENANCE_ENABLED = True
    mocker.patch.object(llm, "get_llm_config", return_value=mocker.Mock(provider="openai"))
    return mocker.patch.object(llm, "chat_completion", return_value='{"sentences":[1]}')


@pytest.fixture
def ctx(workspace, create_user, session_client):
    wiki = Project.objects.create(workspace=workspace, name="团队 Wiki", identifier="WIKI")
    project = Project.objects.create(workspace=workspace, name="出行", identifier="DEM")
    for item in (wiki, project):
        ProjectMember.objects.create(project=item, workspace=workspace, member=create_user, role=20)
    done = State.objects.create(project=project, workspace=workspace, group="completed", name="Done")
    issue = Issue.objects.create(
        name="常发巡检问题分类",
        description_html="<p>推测初始复选框均不勾选。</p>",
        project=project,
        workspace=workspace,
        state=done,
    )
    Issue.objects.filter(pk=issue.pk).update(sequence_id=39)
    comment = IssueComment.objects.create(
        project=project,
        issue=issue,
        workspace=workspace,
        actor=create_user,
        comment_html="<p>【关单结果】</p><p>问题分类可多选筛选，已验收。</p>",
        external_source=RESULT_SOURCE,
    )
    return SimpleNamespace(
        wiki=wiki,
        project=project,
        user=create_user,
        card=issue,
        comment=comment,
        client=session_client,
        base=f"/api/v1/workspaces/{workspace.slug}/wiki-apps/reviews/",
    )


def new_page(ctx, owner=None, private=False):
    page = Page.objects.create(
        workspace=ctx.wiki.workspace,
        name="常发巡检",
        owned_by=owner or ctx.user,
        access=Page.PRIVATE_ACCESS if private else Page.PUBLIC_ACCESS,
        description_html="<p>问题分类只能单选。</p><p>保留说明。</p>",
    )
    ProjectPage.objects.create(page=page, project=ctx.wiki, workspace=ctx.wiki.workspace)
    return page


def new_reader(ctx, *, project_access=True):
    user = User.objects.create(email=f"{uuid4()}@example.test", username=uuid4().hex)
    WorkspaceMember.objects.create(workspace=ctx.wiki.workspace, member=user, role=15)
    for project in (ctx.wiki, ctx.project) if project_access else (ctx.wiki,):
        ProjectMember.objects.create(project=project, workspace=ctx.wiki.workspace, member=user, role=15)
    client = APIClient()
    client.force_authenticate(user=user)
    return user, client


def propose(ctx, **kwargs):
    response = ctx.client.post(ctx.base, {"issue_id": str(ctx.card.pk), **kwargs}, format="json")
    assert response.status_code in (200, 201), response.content
    return response.json()


def act(ctx, row, action, *, expected=200, client=None, **kwargs):
    response = (client or ctx.client).post(
        f"{ctx.base}{row['id']}/", {"action": action, "expected_updated_at": row["updated_at"], **kwargs}, format="json"
    )
    assert response.status_code == expected, response.content
    return response.json()


def test_automatic_delivery_dedup_edit_publish_and_restore(ctx, completion):
    page = new_page(ctx)
    for _ in range(2):
        refresh_wiki_review(str(ctx.wiki.workspace_id), str(ctx.card.pk))
    completion.assert_called_once()
    assert "不勾选" not in completion.call_args.args[1][1]["content"]
    assert WikiReview.objects.count() == 1
    data = ctx.client.get(ctx.base).json()
    assert data["enabled"] and data["can_scan"]
    row = data["results"][0]
    assert row["identifier"] == "DEM-39" and row["status"] == "pending"
    assert row["kind"] == "update" and row["target_id"] == str(page.pk)
    assert row["before"] == "问题分类只能单选。" and "不勾选" not in row["proposal"]
    assert row["source_comment_id"] == str(ctx.comment.pk)
    act(ctx, row, "approve", expected=400)
    edited = act(ctx, row, "edit", proposal="问题分类支持多选。")
    act(ctx, row, "approve", confirm_audience=True, expected=409)
    page.description_html = "<p>问题分类只能单选。</p><p>另一位编辑增加的说明。</p>"
    page.save()
    published = act(ctx, edited, "approve", confirm_audience=True)
    assert published["status"] == "published" and published["index_status"] == "ready"
    assert published["published_page_id"] == str(page.pk)
    assert published["reviewer_id"] == str(ctx.user.pk)
    page.refresh_from_db()
    assert page.live_revision and page.description_html == "<p>问题分类支持多选。</p><p>另一位编辑增加的说明。</p>"
    search = ctx.client.post(
        ctx.base.removesuffix("reviews/") + "ask/",
        {"scope": "wiki", "generate": False, "question": "多选"},
        format="json",
    )
    assert any("多选" in item["excerpt"] for item in search.json()["citations"])
    backup = PageVersion.objects.get(page=page)
    restore = f"/api/workspaces/{ctx.wiki.workspace.slug}/projects/{ctx.wiki.pk}/pages/{page.pk}/versions/{backup.pk}/"
    response = ctx.client.post(restore, {"expected_updated_at": page.updated_at.isoformat()}, format="json")
    assert response.status_code == 200
    historical = ctx.client.get(ctx.base).json()["results"][0]
    assert historical["index_status"] == "superseded"
    assert historical["history"][-1]["version"] == published["published_version"]
    assert propose(ctx)["id"] == published["id"]


def test_changed_paragraph_conflicts_and_retry_does_not_overwrite(ctx):
    page = new_page(ctx)
    row = propose(ctx, page_id=str(page.pk))
    page.description_html = "<p>问题分类已经修订。</p>"
    page.save()
    act(ctx, row, "approve", confirm_audience=True, expected=409)
    conflict = ctx.client.get(ctx.base).json()["results"][0]
    assert conflict["status"] == "recheck"
    retried = act(ctx, conflict, "retry")
    assert retried["before"] == "问题分类已经修订。"
    rejected = act(ctx, retried, "reject", note="不适用")
    assert rejected["status"] == "rejected"
    page.refresh_from_db()
    assert page.description_html == "<p>问题分类已经修订。</p>"
    assert not PageVersion.objects.filter(page=page).exists()


def test_reopen_invalidates_pending_and_disabled_keeps_one_thread(ctx, settings):
    row = propose(ctx)
    todo = State.objects.create(project=ctx.project, workspace=ctx.project.workspace, group="started", name="重开")
    ctx.card.state = todo
    ctx.card.save(update_fields=["state"])
    refresh_wiki_review(ctx.wiki.workspace_id, ctx.card.pk)
    assert ctx.client.get(ctx.base).json()["results"][0]["status"] == "recheck"
    act(ctx, row, "approve", confirm_audience=True, expected=409)
    settings.WIKI_MAINTENANCE_ENABLED = False
    assert not ctx.client.get(ctx.base).json()["enabled"]
    act(ctx, row, "approve", confirm_audience=True, expected=403)
    settings.WIKI_MAINTENANCE_ENABLED = True
    refresh_wiki_review(ctx.wiki.workspace_id, ctx.card.pk)
    assert WikiReview.objects.count() == 1 and not Page.objects.exists()


def test_new_manual_uses_directory_owner_and_plain_text_only(ctx):
    user, reader = new_reader(ctx)
    parent = new_page(ctx, owner=user)
    row = propose(ctx, parent_id=str(parent.pk))
    assert row["kind"] == "draft" and row["owner_id"] == str(user.pk) and not row["can_review"]
    act(ctx, row, "approve", confirm_audience=True, expected=403)
    edited = act(ctx, row, "edit", client=reader, proposal="选择 <测试> 分类。")
    result = act(ctx, edited, "approve", client=reader, confirm_audience=True)
    page = Page.objects.get(pk=result["published_page_id"])
    assert page.parent == parent and page.owned_by == user and "&lt;测试&gt;" in page.description_html
    assert reader.post(ctx.base + "scan/", {}, format="json").status_code == 403


def test_html_acknowledgement_cannot_modify_the_application(ctx):
    app = WikiApplicationVersion.objects.create(
        project=ctx.wiki,
        owner=ctx.user,
        title="常发巡检",
        source=b"zip",
        entry="index.html",
        html_gzip=b"original",
        current=True,
        published_at=timezone.now(),
        terms=[{"id": "filters", "title": "问题分类", "text": "原始词条"}],
        term_count=1,
        path_count=1,
    )
    row = propose(ctx, app_id=str(app.app_id), term_id="filters")
    assert row["kind"] == "html" and row["before"] == "原始词条"
    result = act(ctx, row, "approve", confirm_audience=True)
    assert result["status"] == "acknowledged" and result["index_status"] == "unchanged"
    app.refresh_from_db()
    assert bytes(app.html_gzip) == b"original" and not Page.objects.exists()


def test_private_document_and_revoked_source_remain_invisible(ctx):
    page = new_page(ctx, private=True)
    _, reader = new_reader(ctx)
    row = propose(ctx, page_id=str(page.pk))
    assert reader.get(ctx.base).json()["results"] == []
    act(ctx, row, "approve", client=reader, confirm_audience=True, expected=404)
    ProjectMember.objects.filter(project=ctx.project, member=ctx.user).update(is_active=False)
    assert ctx.client.get(ctx.base).json()["results"] == []
    act(ctx, row, "approve", confirm_audience=True, expected=404)


@pytest.mark.parametrize("reason", ["locked", "archive", "broader_audience", "source_changed"])
def test_publish_rechecks_source_lock_and_audience(ctx, reason):
    page = new_page(ctx)
    row = propose(ctx, page_id=str(page.pk))
    if reason == "locked":
        Page.objects.filter(pk=page.pk).update(is_locked=True)
    if reason == "archive":
        Page.objects.filter(pk=page.pk).update(archived_at=timezone.localdate())
    if reason == "broader_audience":
        new_reader(ctx, project_access=False)
    if reason == "source_changed":
        IssueComment.objects.filter(pk=ctx.comment.pk).update(comment_stripped="新版验收依据")
    act(ctx, row, "approve", confirm_audience=True, expected=409)
    page.refresh_from_db()
    assert page.description_html.startswith("<p>问题分类只能单选") and not page.live_revision


def test_missing_model_and_invalid_output_are_retryable(ctx, completion):
    completion.return_value = '{"sentences":[99]}'
    row = propose(ctx, use_ai=True)
    assert row["status"] == "failed" and not row["proposal"]
    completion.return_value = '{"sentences":[1]}'
    retried = act(ctx, row, "retry", use_ai=True)
    assert retried["status"] == "pending" and "已验收" in retried["proposal"]
    assert not Page.objects.exists()


def test_index_failure_rolls_back_body_and_backup_without_mixing_versions(ctx, mocker):
    page = new_page(ctx)
    row = propose(ctx, page_id=str(page.pk))
    mocker.patch("plane.utils.wiki_maintenance.page_terms", side_effect=RuntimeError("index unavailable"))
    act(ctx, row, "approve", confirm_audience=True, expected=409)
    page.refresh_from_db()
    assert page.description_html.startswith("<p>问题分类只能单选") and not page.live_revision
    assert not PageVersion.objects.filter(page=page).exists()
    failed = ctx.client.get(ctx.base).json()["results"][0]
    assert failed["index_status"] == "failed" and failed["status"] == "failed"
    assert not failed["published_version"] and failed["history"][-1]["action"] == "index_failed"


def test_post_commit_delivery_trigger_and_manual_scan(ctx, mocker, django_capture_on_commit_callbacks, settings):
    dispatch = mocker.patch.object(refresh_wiki_review, "delay")
    with django_capture_on_commit_callbacks(execute=True):
        ctx.comment.comment_html = "<p>已核实多选功能。</p>"
        ctx.comment.save()
        dispatch.assert_not_called()
    dispatch.assert_called_once_with(str(ctx.wiki.workspace_id), str(ctx.card.pk))
    dispatch.reset_mock()
    scan = ctx.client.post(ctx.base + "scan/", {}, format="json")
    assert scan.json() == {"processed": 1}
    dispatch.assert_called_once()
    dispatch.reset_mock()
    settings.WIKI_MAINTENANCE_ENABLED = False
    with django_capture_on_commit_callbacks(execute=True):
        ctx.comment.save()
    dispatch.assert_not_called()
    assert ctx.client.post(ctx.base + "scan/", {}, format="json").status_code == 403


def test_actor_can_retarget_unpublished_draft_on_retry(ctx):
    row = propose(ctx)
    assert row["kind"] == "draft" and row["owner_id"] == str(ctx.user.pk)
    page = new_page(ctx)
    updated = act(ctx, row, "retry", page_id=str(page.pk))
    assert updated["kind"] == "update" and updated["target_id"] == str(page.pk)
    assert WikiReview.objects.count() == 1


def test_unassignable_drafts_are_retained_without_sending_model_context(ctx, completion):
    ProjectMember.objects.filter(project=ctx.wiki, member=ctx.user).update(role=15)
    row = propose(ctx, use_ai=True)
    assert row["status"] == "unassigned" and row["owner_id"] is None
    assert not row["can_review"]
    completion.assert_not_called()
    assert WikiReview.objects.count() == 1


def test_missing_gateway_is_retryable_and_independent_of_answers(ctx, completion, settings):
    settings.WIKI_ANSWERS_ENABLED = False
    llm.get_llm_config.return_value = None
    refresh_wiki_review(ctx.wiki.workspace_id, ctx.card.pk)
    row = ctx.client.get(ctx.base).json()["results"][0]
    assert row["status"] == "failed" and row["proposal"] == ""
    completion.assert_not_called()
    llm.get_llm_config.return_value = SimpleNamespace(provider="openai")
    retry = act(ctx, row, "retry", use_ai=True)
    assert retry["status"] == "pending"
    completion.assert_called_once()


def test_late_generation_cannot_revive_a_reopened_card(ctx, completion):
    def reopen(*args):
        ctx.card.state = State.objects.create(
            project=ctx.project, workspace=ctx.project.workspace, group="started", name="重开"
        )
        ctx.card.save(update_fields=["state"])
        return '{"sentences":[1]}'

    completion.side_effect = reopen
    row = propose(ctx, use_ai=True)
    assert row["status"] == "recheck"
    assert row["history"][-1]["action"] == "recheck"
    assert not Page.objects.exists()


def test_approval_applies_the_visible_edit_without_an_extra_save(ctx):
    page = new_page(ctx)
    row = propose(ctx, page_id=str(page.pk))
    response = act(ctx, row, "approve", confirm_audience=True, proposal="选择一个或多个问题分类。")
    page.refresh_from_db()
    assert page.description_html == "<p>选择一个或多个问题分类。</p><p>保留说明。</p>"
    assert [event["action"] for event in response["history"][-2:]] == ["edited", "published"]


def test_removed_evidence_hides_cached_source_and_proposal_until_rechecked(ctx):
    row = propose(ctx, use_ai=True)
    IssueComment.objects.filter(pk=ctx.comment.pk).update(deleted_at=timezone.now())
    result = ctx.client.get(ctx.base).json()["results"][0]
    assert result["status"] == "recheck"
    assert not result["proposal"] and not result["source_text"] and not result["source_comment_id"]
    act(ctx, row, "approve", confirm_audience=True, expected=409)
    stale = ctx.client.get(ctx.base).json()["results"][0]
    rejected = act(ctx, stale, "reject")
    assert rejected["status"] == "rejected" and not rejected["proposal"]
    assert not Page.objects.exists()


def test_reopen_signal_enqueues_once_after_commit(ctx, mocker, django_capture_on_commit_callbacks):
    dispatch = mocker.patch.object(refresh_wiki_review, "delay")
    with django_capture_on_commit_callbacks(execute=True):
        ctx.card.state = State.objects.create(
            project=ctx.project, workspace=ctx.project.workspace, group="started", name="重开"
        )
        ctx.card.save(update_fields=["state"])
        dispatch.assert_not_called()
    dispatch.assert_called_once_with(str(ctx.wiki.workspace_id), str(ctx.card.pk))


def test_unrelated_single_paragraph_is_preserved(ctx):
    page = new_page(ctx)
    page.description_html = "<p>地图缩放指南。</p>"
    page.save()
    row = propose(ctx, page_id=str(page.pk))
    assert not row["before"]
    act(ctx, row, "approve", confirm_audience=True)
    page.refresh_from_db()
    assert page.description_html.startswith("<p>地图缩放指南。</p>")
    assert row["source_text"] in page.description_html


def test_review_cannot_replace_a_confirmed_live_revision_behind_the_reviewers_back(ctx):
    page = new_page(ctx)
    row = propose(ctx, page_id=str(page.pk))
    url = f"/api/workspaces/{ctx.wiki.workspace.slug}/projects/{ctx.wiki.pk}/pages/{page.pk}/description/"
    payload = {
        "description_binary": b64encode(b"live-version").decode(),
        "description_html": "<p>问题分类已被同事更新。</p>",
    }
    headers = {"HTTP_X_PLANE_LIVE_BASE": sha256(b"").hexdigest(), "HTTP_X_PLANE_LIVE_REVISION": ""}
    assert ctx.client.patch(url, payload, format="json", **headers).status_code == 200
    act(ctx, row, "approve", confirm_audience=True, expected=409)
    latest = ctx.client.get(ctx.base).json()["results"][0]
    reviewed = act(ctx, latest, "retry")
    assert reviewed["before"] == "问题分类已被同事更新。"
    accepted = act(ctx, reviewed, "approve", confirm_audience=True)
    assert accepted["status"] == "published"
    assert ctx.client.patch(url, payload, format="json", **headers).status_code == 409
    assert PageVersion.objects.filter(page=page, description_html=payload["description_html"]).exists()
