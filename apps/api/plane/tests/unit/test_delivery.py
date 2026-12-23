# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.
import pytest
from plane.bgtasks.issue_activities_task import create_issue_activity
from rest_framework.test import APIClient
from plane.db.models import APIToken, Issue, IssueActivity, Project, ProjectMember, State


@pytest.mark.django_db
@pytest.mark.unit
def test_delivery(workspace, create_user):
    project = Project.objects.create(name="Delivery", identifier="DV", workspace=workspace)
    member = ProjectMember.objects.create(project=project, workspace=workspace, member=create_user, role=15)
    state = State.objects.create(name="Todo", group="backlog", project=project, workspace=workspace)
    issue = Issue.objects.create(
        name="Test", project=project, workspace=workspace, state=state, target_date="2026-01-07"
    )
    client = APIClient()
    url = f"/api/workspaces/{workspace.slug}/delivery/"
    assert client.get(url).status_code in (401, 403)
    client.force_login(create_user)
    assert client.get(url).json()["rows"][0]["days"] is None
    pending = []
    create_issue_activity(
        '{"target_date":"2026-01-02"}', {}, issue.id, project.id, workspace.id, create_user.id, pending, 1
    )
    IssueActivity.objects.bulk_create(pending)
    # Pending history does not yet match the live date.
    assert client.get(url).json()["rows"][0]["days"] is None
    assert client.post(url, dict(issue=issue.id, kind="actual", minutes=1441)).status_code == 400
    for old, new in [("2026-01-02", "2026-01-05"), ("2026-01-05", ""), ("", "2026-01-07")]:
        event = IssueActivity.objects.create(
            issue=issue,
            project=project,
            workspace=workspace,
            field="target_date",
            actor=create_user,
            old_value=old,
            new_value=new,
        )
    IssueActivity.objects.create(
        issue=issue,
        project=project,
        workspace=workspace,
        field="assignees",
        old_identifier=create_user.id,
        old_value="原负责人",
    )
    for minutes in [60, 90]:
        assert client.post(url, dict(issue=issue.id, kind="actual", minutes=minutes)).status_code == 200
    assert client.post(url, dict(issue=issue.id, kind="estimate", minutes=120)).status_code == 200
    assert client.post(url, dict(issue=issue.id, kind="reason", activity=event.id, note="等待数据")).status_code == 200
    client = APIClient()
    client.credentials(HTTP_X_API_KEY=APIToken.objects.create(user=create_user).token)
    url = f"/api/v1/workspaces/{workspace.slug}/delivery/"
    row = client.get(url).json()["rows"][0]
    assert (row["delays"], row["days"], row["first"]) == (2, 5, "2026-01-02")
    assert row["events"][-1]["reason"] == "等待数据"
    assert row["events"][-1]["owners"] == ["原负责人"]
    assert row["estimate"] == 120 and [entry["minutes"] for entry in row["logs"]] == [90]
    member.role = 5
    member.save()
    assert not client.get(url).json()["rows"]
    assert client.post(url, dict(issue=issue.id, kind="actual", minutes=90)).status_code == 404
