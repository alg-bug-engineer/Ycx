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
from plane.license.models import Instance, InstanceAdmin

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
    url = reverse("workspace-provision-employee", kwargs={"slug": workspace.slug})
    data = {"email": "Staff@Example.com", "password": "V7!qB2@k", "role": 20}
    assert session_client.post(url, data, format="json").status_code == 403
    instance = Instance.objects.create(
        instance_name="Ycx", instance_id=str(uuid4()), current_version="1", last_checked_at=timezone.now()
    )
    InstanceAdmin.objects.create(user=create_user, instance=instance)
    membership = WorkspaceMember.objects.filter(workspace=workspace, member=create_user)
    membership.update(role=15)
    assert session_client.post(url, data, format="json").status_code == 403
    membership.update(role=20)
    assert session_client.post(url, {**data, "password": "V7!qB2@"}, format="json").status_code == 400
    assert session_client.post(url, {**data, "password": "12345678"}, format="json").status_code == 400
    result = session_client.post(url, data, format="json")
    assert result.status_code == 201
    assert data["password"] not in result.content.decode()
    employee = User.objects.get(email="staff@example.com")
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
