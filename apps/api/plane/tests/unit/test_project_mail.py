# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import pytest

from plane.app.serializers.user import ProfileSerializer
from plane.db.models import Profile, Project, ProjectMember, WorkspaceMember
from plane.utils.assignment_mail import assignment_config

pytestmark = [pytest.mark.unit, pytest.mark.django_db]


def test_project_admin_mail_scope_and_reset(api_client, create_user, workspace):
    api_client.force_authenticate(create_user)
    first, second = [
        Project.objects.create(name=key, identifier=key, workspace=workspace, created_by=create_user)
        for key in ("AAA", "BBB")
    ]
    ProjectMember.objects.create(project=first, member=create_user, role=20)
    url = f"/api/workspaces/{workspace.slug}/projects/{first.id}/assignment-email/"
    other = url.replace(str(first.id), str(second.id))
    assert api_client.get(other).status_code == 403
    initial = api_client.get(url)
    assert initial.status_code == 200
    assert initial.data["inherited"]
    assert set(initial.data) == {"subject", "body", "enabled", "inherited"}
    payload = {"enabled": False, "subject": "任务 {编号}", "body": "查看 {链接}"}
    assert api_client.put(url, {**payload, "subject": "x\ny"}, format="json").status_code == 400
    assert api_client.put(url, payload, format="json").data == {**payload, "inherited": False}
    assert assignment_config(first.id)["CARD_MAIL_ENABLED"] == "0"
    assert assignment_config(first.id)["CARD_MAIL_BODY"] == payload["body"]
    assert assignment_config(second.id) == assignment_config()
    assert api_client.delete(url).data == initial.data
    assert assignment_config(first.id) == assignment_config()
    assert api_client.put(url, payload, format="json").status_code == 200


def test_regular_member_cannot_read_or_edit_mail(api_client, create_user, workspace):
    WorkspaceMember.objects.filter(workspace=workspace, member=create_user).update(role=15)
    project = Project.objects.create(name="Project", identifier="AAA", workspace=workspace)
    ProjectMember.objects.create(project=project, member=create_user, role=15)
    url = f"/api/workspaces/{workspace.slug}/projects/{project.id}/assignment-email/"
    api_client.force_authenticate(create_user)
    assert api_client.get(url).status_code == 403
    assert api_client.put(url, {}, format="json").status_code == 403
    assert api_client.delete(url).status_code == 403


def test_profile_returns_chinese_even_for_legacy_account(create_user):
    profile = Profile(user=create_user, language="en")
    serializer = ProfileSerializer(profile, data={"language": "fr"}, partial=True)
    assert serializer.is_valid()
    assert "language" not in serializer.validated_data
    assert serializer.data["language"] == "zh-CN"


def test_assignment_history(api_client, create_user, workspace):
    from django.utils import timezone
    from plane.db.models import EmailNotificationLog, Issue

    api_client.force_authenticate(create_user)
    for code in ("AAA", "BBB"):
        project = Project.objects.create(workspace=workspace, name=code, identifier=code)
        issue = Issue.objects.create(workspace=workspace, project=project, name=code)
        for status in ("sent", "pending", "unsent"):
            EmailNotificationLog.objects.create(
                entity="assignment",
                entity_name="issue",
                entity_identifier=issue.id,
                triggered_by=create_user,
                receiver=create_user,
                processed_at=None if status == "pending" else timezone.now(),
                sent_at=timezone.now() if status == "sent" else None,
            )
    url = f"/api/workspaces/{workspace.slug}/projects/{project.id}/assignment-email/?history="
    ProjectMember.objects.create(project=project, member=create_user, role=20)
    rows = api_client.get(url + "1").data["results"]
    assert len(rows) == 3 and all(row["title"] == "BBB" for row in rows)
    assert {row["status"] for row in rows} == {"sent", "pending", "unsent"}
    assert api_client.get(url + "2").data["results"] == []
    assert api_client.get(url + "0").status_code == 400
