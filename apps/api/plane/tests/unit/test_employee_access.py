# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from uuid import uuid4

import pytest
from django.urls import reverse
from django.utils import timezone

from plane.authentication.utils.redirection_path import get_redirection_path
from plane.bgtasks.email_notification_task import is_assignment_email
from plane.db.models import Profile, User, WorkspaceMember, UserNotificationPreference

pytestmark = pytest.mark.unit


def test_assignment_requires_matching_recipient_and_added_assignee():
    recipient = uuid4()
    change = {"field": "assignees", "new_identifier": str(recipient)}
    batch = {"actor": [{"issue_activity": change}]}
    assert is_assignment_email(batch, recipient)
    assert not is_assignment_email(batch, uuid4())
    change["field"] = "state"
    assert not is_assignment_email(batch, recipient)
    change.update(field="assignees", old_identifier=str(recipient), new_identifier=None)
    assert not is_assignment_email(batch, recipient)


@pytest.mark.django_db
def test_employee_provisioning(session_client, workspace, create_user):
    from plane.db.models import Project, ProjectMember

    workspace.slug = "ycx"
    workspace.save(update_fields=["slug"])
    project = Project.objects.create(workspace=workspace, name="易出行", identifier="YCX")
    wiki = Project.objects.create(workspace=workspace, name="团队 Wiki", identifier="WIKI")
    url = reverse("workspace-provision-employee", kwargs={"slug": workspace.slug})
    data = {"email": "Staff@Example.com", "password": "V7!qB2@k", "role": 20}
    membership = WorkspaceMember.objects.filter(workspace=workspace, member=create_user)
    membership.update(role=15)
    assert session_client.post(url, data, format="json").status_code == 403
    membership.update(role=20)
    assert session_client.post(url, {**data, "password": "V7!qB2@"}, format="json").status_code == 400
    assert session_client.post(url, {**data, "password": "12345678"}, format="json").status_code == 400
    assert session_client.post(url, {**data, "display_name": "  "}, format="json").status_code == 400
    data["display_name"] = "  张三  "
    result = session_client.post(url, data, format="json")
    assert result.status_code == 201
    assert data["password"] not in result.content.decode()
    employee = User.objects.get(email="staff@example.com")
    memberships = ProjectMember.objects.filter(member=employee, role=15, is_active=True)
    assert set(memberships.values_list("project_id", flat=True)) == {project.pk, wiki.pk}
    assert employee.display_name == "张三"
    assert employee.check_password(data["password"])
    assert Profile.objects.get(user=employee).language == "zh-CN"
    assert get_redirection_path(employee) == workspace.slug
    assert WorkspaceMember.objects.get(workspace=workspace, member=employee).role == 15
    assert UserNotificationPreference.objects.get(user=employee).property_change
    duplicate = {**data, "password": "Cactus!Azure-29-Mountain"}
    assert session_client.post(url, duplicate, format="json").status_code == 409
    employee.refresh_from_db()
    assert employee.check_password(data["password"])


@pytest.mark.django_db
def test_promoted_admin_provisions_every_active_project(session_client, workspace):
    from plane.db.models import Project, ProjectMember, ProjectUserProperty
    from plane.tests.factories import UserFactory, WorkspaceFactory

    admin = UserFactory()
    assert admin != workspace.owner
    membership = WorkspaceMember.objects.create(workspace=workspace, member=admin, role=15)
    public = Project.objects.create(workspace=workspace, identifier="ROAD", name="道路")
    private = Project.objects.create(workspace=workspace, identifier="OPS", name="私有", network=0)
    Project.objects.create(workspace=workspace, identifier="OLD", name="归档", archived_at=timezone.now())
    Project.objects.create(workspace=workspace, identifier="GONE", name="已删除", deleted_at=timezone.now())
    Project.objects.create(workspace=WorkspaceFactory(), identifier="OTHER", name="其他工作区")
    url = reverse("workspace-provision-employee", kwargs={"slug": workspace.slug})
    data = {"email": "staff@example.com", "password": "V7!qB2@k", "role": 20}
    session_client.force_authenticate(user=admin)
    assert session_client.post(url, data, format="json").status_code == 403
    WorkspaceMember.objects.filter(pk=membership.pk).update(role=20, is_active=False)
    assert session_client.post(url, data, format="json").status_code == 403
    WorkspaceMember.objects.filter(pk=membership.pk).update(is_active=True)
    assert session_client.post(url, data, format="json").status_code == 201
    employee = User.objects.get(email=data["email"])
    assert WorkspaceMember.objects.get(member=employee, workspace=workspace).role == 15
    rows = ProjectMember.objects.filter(member=employee)
    assert set(rows.values_list("project_id", "role", "is_active")) == {(public.pk, 15, True), (private.pk, 15, True)}
    props = ProjectUserProperty.objects.filter(user=employee)
    assert set(props.values_list("project_id", flat=True)) == {public.pk, private.pk}
    assert props.values("sort_order").distinct().order_by().count() == 2
    assert session_client.post(url, data, format="json").status_code == 409
    assert rows.count() == props.count() == 2


@pytest.mark.django_db
def test_employee_project_failure_rolls_back_account(session_client, workspace, monkeypatch):
    from plane.db.models import Project, ProjectUserProperty

    Project.objects.create(workspace=workspace, identifier="OPS", name="运维")

    def fail(*args, **kwargs):
        raise RuntimeError("project settings failed")

    monkeypatch.setattr(ProjectUserProperty.objects, "bulk_create", fail)
    url = reverse("workspace-provision-employee", kwargs={"slug": workspace.slug})
    data = {"email": "rollback@example.com", "password": "V7!qB2@k"}
    assert session_client.post(url, data, format="json").status_code == 500
    assert not User.objects.filter(email=data["email"]).exists()


@pytest.mark.django_db
def test_registration_requires_pending_invitation(monkeypatch, workspace):
    from plane.authentication.adapter.base import Adapter
    from plane.authentication.adapter.error import AuthenticationException
    from plane.db.models import WorkspaceMemberInvite

    monkeypatch.setenv("ENABLE_SIGNUP", "1")
    adapter = Adapter(request=None, provider=None)
    email = "uninvited@example.com"
    adapter.set_user_data({"email": email})
    for responded in (False, True):
        if responded:
            WorkspaceMemberInvite.objects.create(
                workspace=workspace, email=email, responded_at=timezone.now(), token="declined"
            )
        with pytest.raises(AuthenticationException) as exc:
            adapter.complete_login_or_signup()
        assert exc.value.error_message == "SIGNUP_DISABLED"
        assert not User.objects.filter(email=email).exists()


@pytest.mark.django_db
def test_assignment_message_in_local_outbox(create_user, workspace, mailoutbox, settings, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from plane.bgtasks import email_notification_task as task

    settings.WEB_URL = "https://ycx.example.com"
    actor = User.objects.create(email="manager@example.com", username="manager", first_name="Manager")
    project = SimpleNamespace(id=uuid4(), identifier="YC", name="研发", workspace=workspace)
    issue = SimpleNamespace(id=uuid4(), project=project, sequence_id=1, name="验收提醒")
    monkeypatch.setattr(task.Issue.objects, "get", Mock(return_value=issue))
    monkeypatch.setattr(task, "redis_instance", lambda: Mock(get=Mock(return_value=None)))
    monkeypatch.setattr(task, "acquire_lock", lambda **kwargs: True)
    monkeypatch.setattr(task, "release_lock", lambda **kwargs: None)
    monkeypatch.setattr(task, "get_email_configuration", lambda: ("localhost", "", "", 25, "0", "0", "ycx@example.com"))
    change = {
        "field": "assignees",
        "new_identifier": str(create_user.id),
        "new_value": create_user.display_name,
        "old_value": "",
        "activity_time": timezone.now().isoformat(),
    }
    task.send_email_notification(str(issue.id), {str(actor.id): [{"issue_activity": change}]}, str(create_user.id), [])
    assert len(mailoutbox) == 1
    message = mailoutbox[0]
    assert message.to == [create_user.email]
    assert message.subject == "【Ycx · 任务分配】YC-1 验收提醒"
    assert f"{settings.WEB_URL}/{workspace.slug}/projects/{project.id}/issues/{issue.id}" in message.alternatives[0][0]


@pytest.mark.django_db
def test_rename_employee(session_client, workspace, create_user):
    from plane.db.models import Issue, IssueAssignee, Project, Workspace

    employee = User.objects.create(username="staff", email="staff@example.org")
    url = reverse("workspace-employee-display-name", kwargs={"slug": workspace.slug, "user_id": employee.id})
    data = {"display_name": "  张三  "}
    assert session_client.patch(url, data, format="json").status_code == 404
    membership = WorkspaceMember.objects.create(workspace=workspace, member=employee, role=15)
    project = Project.objects.create(name="项目", identifier="YCX", workspace=workspace)
    issue = Issue.objects.create(project=project, workspace=workspace, name="任务")
    relation = IssueAssignee.objects.create(issue=issue, project=project, assignee=employee)
    admin = WorkspaceMember.objects.filter(workspace=workspace, member=create_user)
    admin.update(role=15)
    assert session_client.patch(url, data, format="json").status_code == 403
    admin.update(role=20)
    for invalid in [{"display_name": x} for x in ["", None, "a" * 51, "<html>"]] + [{**data, "role": 20}]:
        assert session_client.patch(url, invalid, format="json").status_code == 400
    result = session_client.patch(url, data, format="json")
    assert result.status_code == 200
    assert result.data == {"display_name": "张三"}
    relation.refresh_from_db()
    assert relation.assignee.display_name == "张三"
    assert relation.assignee.email == "staff@example.org"
    assert relation.assignee_id == employee.id
    membership.refresh_from_db()
    assert membership.role == 15
    other = Workspace.objects.create(name="Other", slug="other", owner=employee)
    WorkspaceMember.objects.create(workspace=other, member=employee, role=20)
    assert session_client.patch(url, {"display_name": "李四"}, format="json").status_code == 403
    membership.is_active = False
    membership.save()
    assert session_client.patch(url, data, format="json").status_code == 404
