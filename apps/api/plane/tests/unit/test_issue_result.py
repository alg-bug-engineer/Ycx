# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from plane.api.serializers.intake import IntakeIssueUpdateSerializer
from plane.api.serializers.state import StateSerializer as ApiStateSerializer
from plane.app.serializers.intake import IntakeIssueSerializer
from plane.app.serializers.issue import IssueCreateSerializer
from plane.app.serializers.state import StateSerializer as AppStateSerializer
from plane.bgtasks.issue_automation_task import close_old_issues
from plane.db.models import FileAsset, Intake, IntakeIssue, Issue, IssueComment, Project, ProjectMember, State


pytestmark = [pytest.mark.unit, pytest.mark.django_db, pytest.mark.usefixtures("mock_celery")]


@pytest.fixture
def card(workspace, create_user):
    project = Project.objects.create(name="Team", identifier="TEAM", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, role=15)
    todo, done, cancelled = [
        State.objects.create(project=project, name=group, group=group, default=group == "started")
        for group in ("started", "completed", "cancelled")
    ]
    issue = Issue.objects.create(project=project, state=todo, name="task")
    return SimpleNamespace(project=project, issue=issue, todo=todo, done=done, cancelled=cancelled)


@pytest.fixture(params=["web", "v1"])
def endpoint(request, workspace, card):
    web = request.param == "web"
    client = request.getfixturevalue("session_client" if web else "api_key_client")
    base = f"/api/{'' if web else 'v1/'}workspaces/{workspace.slug}/projects/{card.project.id}/"
    url = base + ("issues/" if web else "work-items/")

    def patch(state, **kwargs):
        data = {"state_id" if web else "state": state, **kwargs}
        return client.patch(f"{url}{card.issue.id}/", data, format="json")

    return SimpleNamespace(client=client, url=url, patch=patch, success=204 if web else 200)


def test_close_write_is_required_escaped_and_repeatable_after_reopening(card, endpoint, create_user):
    for extra in ({}, {"result_text": " \n\u200b"}, {"result_text": 42}, {"result_text": "a" * 4001}):
        response = endpoint.patch(card.done.pk, **extra)
        assert response.status_code == 400 and "result_text" in response.data
    card.issue.refresh_from_db()
    assert card.issue.state == card.todo and not card.issue.completed_at
    assert not card.issue.issue_comments.exists()

    response = endpoint.patch(card.done.pk, result_text=" 已验证\n<script>alert(1)</script> ")
    assert response.status_code == endpoint.success, response.data
    assert "result_text" not in (response.data or {})
    card.issue.refresh_from_db()
    assert card.issue.state == card.done and card.issue.completed_at
    comment = card.issue.issue_comments.get()
    assert comment.actor == create_user and comment.project == card.project
    assert comment.access == "INTERNAL" and comment.external_source == "plane-closure"
    assert "已验证<br>&lt;script&gt;" in comment.comment_html and "<script>" not in comment.comment_html

    # Replays and unrelated edits do not add duplicate comments.
    assert endpoint.patch(card.done.pk, result_text="已验证").status_code == endpoint.success
    assert endpoint.patch(card.done.pk, name="renamed").status_code == endpoint.success
    assert endpoint.patch(card.cancelled.pk).status_code == 400
    assert endpoint.patch(card.todo.pk).status_code == endpoint.success
    assert endpoint.patch(card.done.pk).status_code == 400
    assert endpoint.patch(card.cancelled.pk, result_text="需求取消").status_code == endpoint.success
    assert card.issue.issue_comments.count() == 2


def test_attachment_must_be_an_uploaded_attachment_on_the_same_card(card, endpoint):
    other = Issue.objects.create(project=card.project, name="other")
    asset = FileAsset.objects.create(
        project=card.project,
        workspace=card.project.workspace,
        issue=card.issue,
        asset="files/report",
        entity_type=FileAsset.EntityTypeContext.ISSUE_ATTACHMENT,
        is_uploaded=True,
        attributes={"name": 'test"><script>.html'},
    )
    for patch in (
        {"is_deleted": True},
        {"is_uploaded": False},
        {"deleted_at": timezone.now()},
        {"issue_id": other.pk},
        {"entity_type": FileAsset.EntityTypeContext.ISSUE_DESCRIPTION},
    ):
        FileAsset.all_objects.filter(pk=asset.pk).update(**patch)
        result = endpoint.patch(card.done.pk, result_attachment_id=asset.pk)
        assert result.status_code == 400 and "result_attachment_id" in result.data
        FileAsset.all_objects.filter(pk=asset.pk).update(**{key: getattr(asset, key) for key in patch})
    card.issue.refresh_from_db()
    assert card.issue.state == card.todo
    assert endpoint.patch(card.done.pk, result_attachment_id=asset.pk).status_code == endpoint.success
    html = card.issue.issue_comments.get().comment_html
    assert asset.asset_url in html and "&lt;script&gt;" in html and "<script>" not in html


def test_closed_default_cannot_bypass_results_on_create_or_reset(card, endpoint):
    State.objects.filter(pk=card.todo.pk).update(default=False)
    State.objects.filter(pk=card.done.pk).update(default=True)
    assert endpoint.patch(None).status_code == 400
    assert endpoint.client.post(endpoint.url, {"name": "new"}, format="json").status_code == 400
    result = endpoint.client.post(endpoint.url, {"name": "new", "result_text": "已交付"}, format="json")
    assert result.status_code == 201, result.data
    created = Issue.objects.get(name="new")
    assert created.state == card.done and "已交付" in created.issue_comments.get().comment_html


def test_cannot_close_another_projects_card_or_change_states_without_membership(card, endpoint):
    other = Project.objects.create(name="Other", identifier="OTHER", workspace=card.project.workspace)
    foreign = State.objects.create(name="Done", group="completed", project=other)
    assert endpoint.patch(foreign.pk, result_text="result").status_code == 400
    ProjectMember.objects.filter(project=card.project).update(is_active=False)
    assert endpoint.patch(card.done.pk, result_text="result").status_code == 403
    assert not IssueComment.objects.exists()


def test_failed_comment_rolls_back_transition(card, mocker):
    serializer = IssueCreateSerializer(
        card.issue,
        data={"state_id": card.done.pk, "result_text": "交付"},
        partial=True,
        context={"project_id": card.project.id},
    )
    assert serializer.is_valid(), serializer.errors
    mocker.patch.object(IssueComment.objects, "create", side_effect=RuntimeError("failed"))
    with pytest.raises(RuntimeError, match="failed"):
        serializer.save()
    card.issue.refresh_from_db()
    assert card.issue.state == card.todo and card.issue.completed_at is None


def test_stale_update_cannot_restore_closed_state(card):
    closed = Issue.objects.create(project=card.project, name="closed", state=card.done)
    serializer = IssueCreateSerializer(
        closed, data={"name": "stale"}, partial=True, context={"project_id": card.project.pk}
    )
    assert serializer.is_valid()
    Issue.objects.filter(pk=closed.pk).update(state=card.todo)
    with pytest.raises(ValidationError):
        serializer.save()
    closed.refresh_from_db()
    assert closed.state == card.todo


def test_automatic_close_and_state_regrouping_do_not_bypass_validation(card):
    for serializer in (AppStateSerializer, ApiStateSerializer):
        change = serializer(card.todo, data={"group": "completed"}, partial=True)
        assert not change.is_valid() and "group" in change.errors
    Issue.objects.filter(pk=card.issue.pk).update(updated_at=timezone.now() - timedelta(days=90))
    for target in (card.done, card.cancelled, None):
        Project.objects.filter(pk=card.project.pk).update(default_state=target, close_in=1)
        close_old_issues()
        card.issue.refresh_from_db()
        assert card.issue.state == card.todo


def test_intake_acceptance_cannot_silently_close(card):
    triage = State.objects.create(project=card.project, name="Triage", group="triage")
    issue = Issue.objects.create(project=card.project, name="new", state=triage)
    intake = Intake.objects.create(project=card.project, name="Intake")
    entry = IntakeIssue.objects.create(project=card.project, issue=issue, intake=intake)
    State.objects.filter(pk=card.todo.pk).update(default=False)
    State.objects.filter(pk=card.cancelled.pk).update(default=True)
    for serializer in (IntakeIssueSerializer, IntakeIssueUpdateSerializer):
        change = serializer(entry, data={"status": 1}, partial=True)
        assert not change.is_valid() and "status" in change.errors


def test_workspace_bound_token_respects_scope_on_work_items(card, api_token, api_key_client, create_user):
    from plane.db.models import Workspace

    workspace = card.project.workspace
    other = Workspace.objects.create(name="Other", slug="other", owner=create_user)
    url = f"/api/v1/workspaces/{workspace.slug}/projects/{card.project.pk}/work-items/{card.issue.pk}/"
    payload = {"state": card.done.pk, "result_text": "完成"}
    api_token.workspace = other
    api_token.save(update_fields=["workspace"])
    assert api_key_client.get("/api/v1/users/me/").status_code == 200
    assert api_key_client.get(f"/api/v1/workspaces/{workspace.slug}/delivery/").status_code == 403
    assert api_key_client.patch(url, payload, format="json").status_code == 403
    assert not card.issue.issue_comments.exists()

    api_token.workspace = workspace
    api_token.save(update_fields=["workspace"])
    assert api_key_client.patch(url, payload, format="json").status_code == 200


def test_closure_source_cannot_be_forged_by_ordinary_api_comments(card, api_key_client):
    workspace = card.project.workspace
    url = f"/api/v1/workspaces/{workspace.slug}/projects/{card.project.pk}/work-items/{card.issue.pk}/comments/"
    payload = {"external_source": "plane-closure", "comment_html": "<p>【关单结果】fake</p>"}
    response = api_key_client.post(url, payload, format="json")
    assert response.status_code == 400 and "external_source" in response.data
    assert not card.issue.issue_comments.exists()


def test_periodic_target_required_before_completion(card, endpoint):
    from django.utils import timezone
    from plane.db.models.issue import CardPlan, CardRun

    parent = Issue.objects.create(project=card.project, state=card.todo, name="daily")
    run = CardRun.objects.create(
        plan=CardPlan.objects.create(issue=parent),
        issue=card.issue,
        target=3,
        day=timezone.now().date(),
        due=timezone.now(),
    )
    assert endpoint.patch(card.done.pk, result_text="done").status_code == 400
    run.actual = 3
    run.save()
    assert endpoint.patch(card.done.pk, result_text="done").status_code == endpoint.success
