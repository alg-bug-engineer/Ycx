# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""``stack_email_notification`` must hand each per-issue email only that issue's log ids.

Previously every email for a receiver got all of the receiver's log ids, so the
concurrent send tasks updated the same ``email_notification_logs`` rows and
deadlocked (and the first email marked every issue's logs as sent).
"""

from unittest import mock
from uuid import uuid4

import pytest

from plane.bgtasks.email_notification_task import stack_email_notification
from plane.db.models import EmailNotificationLog


@pytest.mark.unit
@pytest.mark.django_db
def test_each_email_gets_only_its_issue_log_ids(create_user):
    issue_a, issue_b = uuid4(), uuid4()
    logs = {
        issue: [
            EmailNotificationLog.objects.create(
                receiver=create_user,
                triggered_by=create_user,
                entity_identifier=issue,
                entity_name="issue",
                entity="issue",
                data={},
            ).id
            for _ in range(2)
        ]
        for issue in (issue_a, issue_b)
    }

    with mock.patch("plane.bgtasks.email_notification_task.send_email_notification.delay") as delay:
        stack_email_notification()

    sent = {call.kwargs["issue_id"]: sorted(call.kwargs["email_notification_ids"]) for call in delay.call_args_list}
    assert sent == {issue: sorted(ids) for issue, ids in logs.items()}
    assert not EmailNotificationLog.objects.filter(processed_at__isnull=True).exists()


@pytest.mark.unit
@pytest.mark.django_db
@pytest.mark.parametrize(
    "created,before,after,expected",
    [
        (True, "", "", ""),
        (True, "", "a", "a"),
        (True, "", "ab", "ab"),
        (False, "", "b", "b"),
        (False, "a", "b", "b"),
        (False, "a", "a", ""),
        (False, "a", "", ""),
        (False, "ab", "bc", "c"),
    ],
)
def test_only_added_assignees_receive_mail(
    created, before, after, expected, settings, mailoutbox, create_user, workspace, monkeypatch
):
    import json
    from django.core.mail import get_connection
    from plane.bgtasks import email_notification_task as mail
    from plane.bgtasks.notification_task import notifications
    from plane.db.models import Issue, IssueAssignee, Project, ProjectMember, User

    settings.CARD_SMTP_HOST = "smtp.exmail.qq.com"
    settings.CARD_EMAIL_FROM = "sender@example.org"
    settings.WEB_URL = "http://example.org:8001"
    project = Project.objects.create(name="测试", identifier="YCX", workspace=workspace, created_by=create_user)
    users = {"a": create_user}
    for key in "bc":
        users[key] = User.objects.create(username=key, email=f"{key}@example.org")
    for user in users.values():
        ProjectMember.objects.create(project=project, member=user, role=15)
    issue = Issue.objects.create(name="道路核查", project=project, workspace=workspace, created_by=create_user)
    for key in after:
        IssueAssignee.objects.create(project=project, issue=issue, assignee=users[key])

    monkeypatch.setattr(mail, "card_connection", lambda: get_connection())
    monkeypatch.setattr(mail, "acquire_lock", lambda key: True)
    monkeypatch.setattr(mail, "release_lock", lambda key: None)
    monkeypatch.setattr(mail.deliver_assignment, "delay", mail.deliver_assignment.run)
    for _ in range(2):
        notifications(
            "issue.activity.created" if created else "issue.activity.updated",
            str(issue.id),
            str(project.id),
            str(create_user.id),
            False,
            "[]",
            json.dumps({"assignees": [str(users[k].id) for k in after]}),
            None if created else json.dumps({"assignee_ids": [str(users[k].id) for k in before]}),
        )
    assert sorted(m.to[0] for m in mailoutbox) == sorted(users[k].email for k in expected)
    assert EmailNotificationLog.objects.filter(sent_at__isnull=False).count() == len(expected)
    for message in mailoutbox:
        assert len(message.to) == 1
        assert message.from_email == settings.CARD_EMAIL_FROM
        assert issue.name in message.subject
        assert f"{settings.WEB_URL}/{workspace.slug}/browse/YCX-{issue.sequence_id}" in message.body


@pytest.mark.unit
def test_assignment_template_plain_text(settings, monkeypatch):
    from types import SimpleNamespace
    from plane.bgtasks import email_notification_task as mail

    settings.WEB_URL = "https://example.org"
    monkeypatch.setattr(mail, "card_connection", mock.Mock())
    user = SimpleNamespace(display_name="李明", email="test@example.org")
    project = SimpleNamespace(identifier="YCX", name="项目", workspace=SimpleNamespace(slug="ycx"))
    issue = SimpleNamespace(name="检查{链接}\r\n", sequence_id=3, project=project, target_date=None)
    message = mail.assignment_message(
        issue,
        user,
        {
            "CARD_MAIL_SUBJECT": "{编号} {标题}",
            "CARD_MAIL_BODY": "{负责人}：{项目}，{截止日期}，{链接}",
        },
    )
    assert message.subject == "YCX-3 检查{链接}"
    assert message.body == "李明：项目，未设置，https://example.org/ycx/browse/YCX-3"
