# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Exercise the three independent service switches against the same live Django data."""

from itertools import product
from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from plane.bgtasks.wiki_review_task import refresh_wiki_review
from plane.db.models import (
    APIToken,
    Issue,
    IssueComment,
    Page,
    PageVersion,
    Project,
    ProjectMember,
    ProjectPage,
    State,
    User,
    UserRecentVisit,
    WikiApplicationVersion,
    WikiComment,
    WikiReview,
    WorkspaceMember,
)
from plane.utils import llm
from plane.utils.issue_result import RESULT_SOURCE
from plane.utils.wiki_documents import block_anchor

pytestmark = [pytest.mark.unit, pytest.mark.django_db]


def _switch(settings, preview, answers, maintenance):
    settings.WIKI_PREVIEW_ENABLED = preview
    settings.WIKI_ANSWERS_ENABLED = answers
    settings.WIKI_MAINTENANCE_ENABLED = maintenance


def _preview(client, base, text):
    upload = SimpleUploadedFile("guide.html", f'<h2 id="guide">{text}</h2>'.encode())
    response = client.post(base + "preview/", {"file": upload}, format="multipart")
    assert response.status_code == 201
    return response.json()


@pytest.fixture
def ctx(workspace, create_user, settings, mocker):
    _switch(settings, True, True, True)
    completion = mocker.patch.object(llm, "chat_completion", return_value='{"sentences":[1]}')
    config = mocker.patch.object(llm, "get_llm_config", return_value=mocker.Mock(provider="openai"))
    audit = mocker.patch("plane.middleware.logger.process_logs.delay")
    dispatch = mocker.patch.object(refresh_wiki_review, "delay")
    wiki = Project.objects.create(workspace=workspace, identifier="WIKI", name="团队 Wiki", page_view=True)
    project = Project.objects.create(workspace=workspace, identifier="DEM", name="演示项目")
    for item in (wiki, project):
        ProjectMember.objects.create(workspace=workspace, project=item, member=create_user, role=20)
    state = State.objects.create(workspace=workspace, project=project, name="Done", group="completed")
    card = Issue.objects.create(workspace=workspace, project=project, state=state, name="机柜视频检查")
    comment = IssueComment.objects.create(
        workspace=workspace,
        project=project,
        issue=card,
        actor=create_user,
        comment_html="<p>【关单结果】</p><p>交付清单支持标记。</p>",
        external_source=RESULT_SOURCE,
    )
    base = f"/api/v1/workspaces/{workspace.slug}/wiki-apps/"
    client = APIClient()
    client.force_login(create_user)
    upload = _preview(client, base, "河道告警阈值。")
    release = client.post(
        base + "publish/", {"version": upload["version"], "title": "河道告警手册", "is_private": True}, format="json"
    )
    assert release.status_code == 200
    draft = _preview(client, base, "草稿绝密内容。")
    return SimpleNamespace(
        workspace=workspace,
        user=create_user,
        wiki=wiki,
        card=card,
        closure=comment,
        client=client,
        base=base,
        version=release.json()["version"],
        url=base + release.json()["id"] + "/?term=section%3Aguide",
        draft=base + "drafts/" + draft["version"] + "/",
        audit=audit,
        dispatch=dispatch,
        config=config,
        completion=completion,
    )


def _ask(ctx, *, generate=True, client=None):
    response = (client or ctx.client).post(
        ctx.base + "ask/", {"question": "河道告警阈值", "scope": "wiki", "generate": generate}, format="json"
    )
    assert response.status_code == 200
    result = response.json()
    assert [item["version"] for item in result["citations"]] == [ctx.version]
    assert "草稿绝密" not in response.content.decode()
    return result


@pytest.mark.parametrize("preview,answers,maintenance", product((False, True), repeat=3))
def test_eight_switch_combinations_and_recovery(ctx, settings, preview, answers, maintenance):
    _switch(settings, preview, answers, maintenance)
    for url in (ctx.url, ctx.draft):
        response = ctx.client.get(url)
        assert response.status_code == (200 if preview else 503)
        assert ("html" in response.json()) is preview
        assert response["Cache-Control"] == "private, no-store"
    assert UserRecentVisit.objects.filter(user=ctx.user, entity_name="wiki_app").count() == int(preview)
    assert _ask(ctx, generate=False)["status"] == "search"
    ctx.config.assert_not_called()
    result = _ask(ctx)
    assert result["status"] == ("answered" if answers else "unavailable")
    assert ctx.completion.call_count == ctx.config.call_count == int(answers)
    if not answers:
        assert "全文搜索" in result["answer"]
    # Run the worker synchronously to exercise even a delivery that was already queued.
    refresh_wiki_review(str(ctx.workspace.pk), str(ctx.card.pk))
    assert ctx.completion.call_count == int(answers) + int(maintenance)
    listing = ctx.client.get(ctx.base + "reviews/").json()
    assert listing["enabled"] is maintenance
    assert len(listing["results"]) == int(maintenance)
    assert not Page.objects.exists()
    if not maintenance:
        assert ctx.client.post(ctx.base + "reviews/scan/", {}, format="json").status_code == 403
        ctx.dispatch.assert_not_called()

    _switch(settings, True, True, True)
    assert ctx.client.get(ctx.url).json()["anchor"] == "guide"
    assert "草稿绝密" in ctx.client.get(ctx.draft).json()["html"]
    assert _ask(ctx)["status"] == "answered"
    refresh_wiki_review(str(ctx.workspace.pk), str(ctx.card.pk))
    assert ctx.completion.call_count == int(answers) + 2
    review = WikiReview.objects.get(issue=ctx.card)
    assert review.status == "pending" and "交付清单" in review.proposal
    assert not Page.objects.exists()
    assert str(WikiApplicationVersion.objects.get(current=True).id) == ctx.version


def test_all_off_keeps_manual_changes_versions_review_history_and_redacted_audit(
    ctx, settings, django_capture_on_commit_callbacks, mocker
):
    page_updated = mocker.patch("plane.app.views.page.base.page_transaction.delay")
    reviews = ctx.base + "reviews/"
    initial = ctx.client.post(reviews, {"issue_id": str(ctx.card.pk)}, format="json")
    assert initial.status_code == 201
    row = initial.json()
    assert row["history"]
    page = Page.objects.create(
        workspace=ctx.workspace, owned_by=ctx.user, name="操作文档", description_html="<p>初稿</p>", access=1
    )
    ProjectPage.objects.create(workspace=ctx.workspace, page=page, project=ctx.wiki)
    detail = f"/api/workspaces/{ctx.workspace.slug}/projects/{ctx.wiki.pk}/pages/{page.pk}/"
    comments = f"{ctx.base}pages/{page.pk}/comments/"
    _switch(settings, False, False, False)
    saved = ctx.client.patch(detail, {"description_html": "<p>人工修订</p>"}, format="json")
    assert saved.status_code == 200
    page_updated.assert_called_once()
    backup = PageVersion.objects.get(page=page)
    assert backup.owned_by_id == ctx.user.pk and "初稿" in backup.description_html
    token_client = APIClient()
    token_client.credentials(HTTP_X_API_KEY=APIToken.objects.create(user=ctx.user).token)
    ctx.audit.reset_mock()
    payload = {"anchor": block_anchor(0, "人工修订"), "body": "请核对交付内容。"}
    posted = token_client.post(comments, payload, format="json")
    assert posted.status_code == 201
    assert token_client.get(ctx.url).status_code == 503
    assert _ask(ctx, client=token_client)["status"] == "unavailable"
    review_url = reviews + row["id"] + "/"
    edit = {"action": "edit", "expected_updated_at": row["updated_at"], "proposal": "人工审核建议"}
    assert token_client.post(review_url, edit, format="json").status_code == 403
    events = [call.kwargs["log_data"] for call in ctx.audit.call_args_list]
    assert [event["response_code"] for event in events] == [201, 503, 200, 403]
    assert all(event["body"] is event["response_body"] is None and not event["query_params"] for event in events)
    assert ctx.client.get(reviews).json()["results"][0]["history"] == row["history"]
    with django_capture_on_commit_callbacks(execute=True):
        ctx.closure.save()
    ctx.dispatch.assert_not_called()
    ctx.completion.assert_not_called()

    Page.objects.filter(pk=page.pk).update(is_locked=True)
    assert ctx.client.patch(detail, {"name": "不能修改"}, format="json").status_code == 400
    assert ctx.client.post(comments, payload, format="json").status_code == 403
    _switch(settings, True, True, True)
    assert ctx.client.get(detail + "?track_visit=false").json()["description_html"] == "<p>人工修订</p>"
    assert ctx.client.get(comments).json()[0]["body"] == payload["body"]
    assert WikiComment.objects.filter(page=page, author=ctx.user).count() == 1
    assert PageVersion.objects.filter(page=page).count() == 1
    accepted = ctx.client.post(review_url, edit, format="json")
    assert accepted.status_code == 200
    assert accepted.json()["history"][:-1] == row["history"]
    with django_capture_on_commit_callbacks(execute=True):
        ctx.closure.save()
    ctx.dispatch.assert_called_once_with(str(ctx.workspace.pk), str(ctx.card.pk))


def test_disabled_fallback_and_recovery_never_bypass_permission_changes(ctx, settings):
    review = ctx.client.post(ctx.base + "reviews/", {"issue_id": str(ctx.card.pk)}, format="json")
    assert review.status_code == 201
    page = Page.objects.create(
        workspace=ctx.workspace, owned_by=ctx.user, name="保密指南", description_html="<p>河道告警绝密</p>", access=1
    )
    ProjectPage.objects.create(workspace=ctx.workspace, page=page, project=ctx.wiki)
    comments = f"{ctx.base}pages/{page.pk}/comments/"
    payload = {"anchor": block_anchor(0, "河道告警绝密"), "body": "内部讨论。"}
    assert ctx.client.post(comments, payload, format="json").status_code == 201
    guest = User.objects.create(email="switch-reader@example.test", username="switch-reader")
    WorkspaceMember.objects.create(workspace=ctx.workspace, member=guest, role=15)
    membership = ProjectMember.objects.create(workspace=ctx.workspace, project=ctx.wiki, member=guest, role=15)
    reader = APIClient()
    reader.force_login(guest)
    for enabled in (True, False, True):
        _switch(settings, enabled, enabled, enabled)
        for path in (ctx.url, ctx.draft):
            response = reader.get(path)
            assert response.status_code == (404 if enabled else 503)
            assert "html" not in response.json()
        assert reader.get(ctx.base).json() == []
        assert not reader.get(ctx.base + "home/").json()["updates"]
        assert reader.get(comments).status_code == 404
        assert reader.post(comments, payload, format="json").status_code == 404
        answer = reader.post(ctx.base + "ask/", {"question": "河道告警阈值"}, format="json")
        assert answer.json()["citations"] == [] and "河道告警" not in answer.content.decode()
        assert reader.get(ctx.base + "reviews/").json()["results"] == []
    _switch(settings, False, False, False)
    ProjectMember.objects.filter(pk=membership.pk).update(is_active=False)
    for enabled in (False, True):
        _switch(settings, enabled, enabled, enabled)
        for url in (ctx.base, ctx.url, ctx.base + "home/", ctx.base + "reviews/"):
            assert reader.get(url).status_code == 404
        assert reader.post(ctx.base + "ask/", {"question": "河道告警"}, format="json").status_code == 404
    ctx.completion.assert_not_called()


def test_maintenance_paused_during_completion_ignores_late_result_then_allows_retry(ctx, settings):
    def disable_before_response(config, messages):
        settings.WIKI_MAINTENANCE_ENABLED = False
        return '{"sentences":[1]}'

    ctx.completion.side_effect = disable_before_response
    refresh_wiki_review(str(ctx.workspace.pk), str(ctx.card.pk))
    old = WikiReview.objects.get(issue=ctx.card)
    assert [event["action"] for event in old.history] == ["queued"]
    assert old.status == "pending" and not Page.objects.exists()
    url = f"{ctx.base}reviews/{old.pk}/"
    retry = {"action": "retry", "expected_updated_at": old.updated_at.isoformat(), "use_ai": True}
    assert ctx.client.post(url, retry, format="json").status_code == 403
    ctx.completion.side_effect = None
    settings.WIKI_MAINTENANCE_ENABLED = True
    refreshed = ctx.client.post(url, retry, format="json")
    assert refreshed.status_code == 200
    assert [event["action"] for event in refreshed.json()["history"]] == ["queued", "retry", "generated"]
    assert WikiReview.objects.count() == 1 and not Page.objects.exists()
    assert ctx.completion.call_count == 2
