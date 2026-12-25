# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import json
import logging
import re
from datetime import datetime
from pathlib import Path
from smtplib import SMTPException
from uuid import UUID

from bs4 import BeautifulSoup

# Third party imports
from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.template.loader import render_to_string

# Django imports
from django.utils import timezone

# Module imports
from plane.db.models import EmailNotificationLog, Issue, IssueAssignee, ProjectMember, User
from plane.utils.assignment_mail import assignment_config
from plane.utils.instance_config_variables.core import ASSIGNMENT_DEFAULTS
from plane.license.utils.instance_value import get_email_configuration
from plane.settings.redis import redis_instance
from plane.utils.email import generate_plain_text_from_html
from plane.utils.exception_logger import log_exception


def is_assignment_email(notification_data, receiver_id):
    return any(
        activity.get("field") == "assignees" and str(activity.get("new_identifier")) == str(receiver_id)
        for changes in notification_data.values()
        for change in changes
        if (activity := change.get("issue_activity"))
    )


def remove_unwanted_characters(input_text):
    # Remove only control characters and potentially problematic characters for email subjects
    processed_text = re.sub(r"[\x00-\x1F\x7F-\x9F]", "", input_text)
    return processed_text


# acquire and delete redis lock
def acquire_lock(lock_id, expire_time=300):
    redis_client = redis_instance()
    """Attempt to acquire a lock with a specified expiration time."""
    return redis_client.set(lock_id, "true", nx=True, ex=expire_time)


def release_lock(lock_id):
    """Release a lock."""
    redis_client = redis_instance()
    redis_client.delete(lock_id)


@shared_task
def stack_email_notification():
    if settings.CARD_SMTP_HOST:
        for pk in EmailNotificationLog.objects.filter(
            entity="assignment", sent_at__isnull=True, processed_at__isnull=True
        ).values_list("pk", flat=True):
            deliver_assignment.delay(str(pk))
        return
    # get all email notifications
    email_notifications = (
        EmailNotificationLog.objects.filter(processed_at__isnull=True)
        .exclude(entity__in=["assignment", "daily_report"])
        .order_by("receiver")
        .values()
    )

    # Create the below format for each of the issues
    # {"issue_id" : { "actor_id1": [ { data }, { data } ], "actor_id2": [ { data }, { data } ] }}

    # Convert to unique receivers list
    receivers = list(set([str(notification.get("receiver_id")) for notification in email_notifications]))
    processed_notifications = []
    emails_to_send = []
    # Loop through all the issues to create the emails
    for receiver_id in receivers:
        # Notification triggered for the receiver
        receiver_notifications = [
            notification for notification in email_notifications if str(notification.get("receiver_id")) == receiver_id
        ]
        # create payload for all issues
        payload = {}
        # log ids per issue, so each email only marks its own logs as sent
        email_notification_ids = {}
        for receiver_notification in receiver_notifications:
            issue_id = receiver_notification.get("entity_identifier")
            payload.setdefault(issue_id, {}).setdefault(str(receiver_notification.get("triggered_by_id")), []).append(
                receiver_notification.get("data")
            )
            # append processed notifications
            processed_notifications.append(receiver_notification.get("id"))
            email_notification_ids.setdefault(issue_id, []).append(receiver_notification.get("id"))

        for issue_id, notification_data in payload.items():
            emails_to_send.append((issue_id, notification_data, receiver_id, email_notification_ids[issue_id]))

    # Mark the logs processed before dispatching, so this update never races the
    # send tasks' `sent_at` updates on the same rows
    EmailNotificationLog.objects.filter(pk__in=processed_notifications).update(processed_at=timezone.now())

    # Create emails for all the issues
    for issue_id, notification_data, receiver_id, ids in emails_to_send:
        send_email_notification.delay(
            issue_id=issue_id,
            notification_data=notification_data,
            receiver_id=receiver_id,
            email_notification_ids=ids,
        )


def create_payload(notification_data):
    # return format {"actor_id":  { "key": { "old_value": [], "new_value": [] } }}
    data = {}
    for actor_id, changes in notification_data.items():
        for change in changes:
            issue_activity = change.get("issue_activity")
            if issue_activity:  # Ensure issue_activity is not None
                field = issue_activity.get("field")
                old_value = str(issue_activity.get("old_value"))
                new_value = str(issue_activity.get("new_value"))

                # Append old_value if it's not empty and not already in the list
                if old_value:
                    (
                        data.setdefault(actor_id, {})
                        .setdefault(field, {})
                        .setdefault("old_value", [])
                        .append(old_value)
                        if old_value not in data.setdefault(actor_id, {}).setdefault(field, {}).get("old_value", [])
                        else None
                    )

                # Append new_value if it's not empty and not already in the list
                if new_value:
                    (
                        data.setdefault(actor_id, {})
                        .setdefault(field, {})
                        .setdefault("new_value", [])
                        .append(new_value)
                        if new_value not in data.setdefault(actor_id, {}).setdefault(field, {}).get("new_value", [])
                        else None
                    )

                if not data.get("actor_id", {}).get("activity_time", False):
                    data[actor_id]["activity_time"] = str(
                        datetime.fromisoformat(issue_activity.get("activity_time").rstrip("Z")).strftime(
                            "%Y-%m-%d %H:%M:%S"
                        )
                    )

    return data


def process_mention(mention_component):
    soup = BeautifulSoup(mention_component, "html.parser")
    mentions = soup.find_all("mention-component")
    for mention in mentions:
        user_id = mention["entity_identifier"]
        user = User.objects.get(pk=user_id)
        user_name = user.display_name
        highlighted_name = f"@{user_name}"
        mention.replace_with(highlighted_name)
    return str(soup)


def process_html_content(content):
    if content is None:
        return None
    processed_content_list = []
    for html_content in content:
        processed_content = process_mention(html_content)
        processed_content_list.append(processed_content)
    return processed_content_list


@shared_task
def send_email_notification(issue_id, notification_data, receiver_id, email_notification_ids):
    # Convert UUIDs to a sorted, concatenated string
    sorted_ids = sorted(email_notification_ids)
    ids_str = "_".join(str(id) for id in sorted_ids)
    lock_id = f"send_email_notif_{issue_id}_{receiver_id}_{ids_str}"

    # acquire the lock for sending emails
    try:
        if acquire_lock(lock_id=lock_id):
            # get the redis instance
            ri = redis_instance()
            base_api = ri.get(str(issue_id)).decode() if ri.get(str(issue_id)) else None

            # The task may outlive the cached request origin.
            if not base_api:
                base_api = (settings.WEB_URL or "").rstrip("/")
                if not base_api:
                    return

            data = create_payload(notification_data=notification_data)

            # Get email configurations
            (
                EMAIL_HOST,
                EMAIL_HOST_USER,
                EMAIL_HOST_PASSWORD,
                EMAIL_PORT,
                EMAIL_USE_TLS,
                EMAIL_USE_SSL,
                EMAIL_FROM,
            ) = get_email_configuration()

            receiver = User.objects.get(pk=receiver_id)
            issue = Issue.objects.get(pk=issue_id)
            template_data = []
            total_changes = 0
            comments = []
            actors_involved = []
            for actor_id, changes in data.items():
                actor = User.objects.get(pk=actor_id)
                total_changes = total_changes + len(changes)
                comment = changes.pop("comment", False)
                mention = changes.pop("mention", False)
                actors_involved.append(actor_id)
                if comment:
                    comments.append(
                        {
                            "actor_comments": comment,
                            "actor_detail": {
                                "avatar_url": f"{base_api}{actor.avatar_url}",
                                "first_name": actor.first_name,
                                "last_name": actor.last_name,
                            },
                        }
                    )
                if mention:
                    mention["new_value"] = process_html_content(mention.get("new_value"))
                    mention["old_value"] = process_html_content(mention.get("old_value"))
                    comments.append(
                        {
                            "actor_comments": mention,
                            "actor_detail": {
                                "avatar_url": f"{base_api}{actor.avatar_url}",
                                "first_name": actor.first_name,
                                "last_name": actor.last_name,
                            },
                        }
                    )
                activity_time = changes.pop("activity_time")
                # Parse the input string into a datetime object
                formatted_time = datetime.strptime(activity_time, "%Y-%m-%d %H:%M:%S").strftime("%H:%M %p")

                if changes:
                    template_data.append(
                        {
                            "actor_detail": {
                                "avatar_url": f"{base_api}{actor.avatar_url}",
                                "first_name": actor.first_name,
                                "last_name": actor.last_name,
                            },
                            "changes": changes,
                            "issue_details": {
                                "name": issue.name,
                                "identifier": f"{issue.project.identifier}-{issue.sequence_id}",
                            },
                            "activity_time": str(formatted_time),
                        }
                    )

            summary = "Updates were made to the issue by"

            # Send the mail
            subject = f"{issue.project.identifier}-{issue.sequence_id} {remove_unwanted_characters(issue.name)}"
            if is_assignment_email(notification_data, receiver_id):
                subject = f"【Ycx · 任务分配】{subject}"
                summary = "以下成员向你分配了任务"
            context = {
                "data": template_data,
                "summary": summary,
                "actors_involved": len(set(actors_involved)),
                "issue": {
                    "issue_identifier": f"{str(issue.project.identifier)}-{str(issue.sequence_id)}",
                    "name": issue.name,
                    "issue_url": f"{base_api}/{str(issue.project.workspace.slug)}/projects/{str(issue.project.id)}/issues/{str(issue.id)}",  # noqa: E501
                },
                "receiver": {"email": receiver.email},
                "issue_url": f"{base_api}/{str(issue.project.workspace.slug)}/projects/{str(issue.project.id)}/issues/{str(issue.id)}",  # noqa: E501
                "project_url": f"{base_api}/{str(issue.project.workspace.slug)}/projects/{str(issue.project.id)}/issues/",  # noqa: E501
                "workspace": str(issue.project.workspace.slug),
                "project": str(issue.project.name),
                "user_preference": f"{base_api}/{str(issue.project.workspace.slug)}/settings/account/notifications/",
                "comments": comments,
                "entity_type": "issue",
            }
            html_content = render_to_string("emails/notifications/issue-updates.html", context)
            text_content = generate_plain_text_from_html(html_content)

            try:
                connection = get_connection(
                    host=EMAIL_HOST,
                    port=int(EMAIL_PORT),
                    username=EMAIL_HOST_USER,
                    password=EMAIL_HOST_PASSWORD,
                    use_tls=EMAIL_USE_TLS == "1",
                    use_ssl=EMAIL_USE_SSL == "1",
                )

                msg = EmailMultiAlternatives(
                    subject=subject,
                    body=text_content,
                    from_email=EMAIL_FROM,
                    to=[receiver.email],
                    connection=connection,
                )
                msg.attach_alternative(html_content, "text/html")
                msg.send()
                logging.getLogger("plane.worker").info("Email Sent Successfully")

                # Update the logs
                EmailNotificationLog.objects.filter(pk__in=email_notification_ids).update(sent_at=timezone.now())

                # release the lock
                release_lock(lock_id=lock_id)
                return
            except Exception as e:
                log_exception(e)
                # release the lock
                release_lock(lock_id=lock_id)
                return
        else:
            logging.getLogger("plane.worker").info("Duplicate email received skipping")
            return
    except (Issue.DoesNotExist, User.DoesNotExist):
        release_lock(lock_id=lock_id)
        return
    except Exception as e:
        log_exception(e)
        release_lock(lock_id=lock_id)
        return


def assignment_ids(snapshot):
    data = json.loads(snapshot or "{}") or {}
    values = data.get("assignee_ids", data.get("assignees")) or []
    return {UUID(str(value["id"] if isinstance(value, dict) else value)) for value in values}


def queue_assignment_emails(issue_id, project_id, actor_id, created, requested, previous):
    # The saved relation also covers project defaults and self-assignment on creation.
    assignments = IssueAssignee.objects.filter(
        issue_id=issue_id, project_id=project_id, issue__is_draft=False, issue__deleted_at__isnull=True
    )
    if not created:
        added = assignment_ids(requested) - assignment_ids(previous)
        if not added:
            return
        assignments = assignments.filter(assignee_id__in=added)
    if settings.CARD_SMTP_PASSWORD_FILE and not Path(settings.CARD_SMTP_PASSWORD_FILE).is_file():
        logging.getLogger("plane.worker").warning("Assignment mail skipped: SMTP credentials not configured")
        return
    if assignment_config(project_id)["CARD_MAIL_ENABLED"] != "1":
        return
    for relation in assignments:
        # One durable notification per saved assignment, including redelivered events.
        log, new = EmailNotificationLog.objects.get_or_create(
            pk=relation.id,
            defaults={
                "entity": "assignment",
                "entity_name": "issue",
                "entity_identifier": issue_id,
                "triggered_by_id": actor_id,
                "receiver_id": relation.assignee_id,
                "data": {},
            },
        )
        if new:
            deliver_assignment.delay(str(log.pk))


def card_connection():
    security = settings.CARD_SMTP_SECURITY
    if security not in {"ssl", "starttls"}:
        raise ValueError("CARD_SMTP_SECURITY must be ssl or starttls")
    password = settings.CARD_SMTP_PASSWORD
    if settings.CARD_SMTP_PASSWORD_FILE:
        password = Path(settings.CARD_SMTP_PASSWORD_FILE).read_text().strip()
    if settings.CARD_SMTP_USER and not password:
        raise ValueError("Card SMTP credentials missing")
    return get_connection(
        backend="django.core.mail.backends.smtp.EmailBackend",
        host=settings.CARD_SMTP_HOST,
        port=int(settings.CARD_SMTP_PORT),
        username=settings.CARD_SMTP_USER,
        password=password,
        use_tls=security == "starttls",
        use_ssl=security == "ssl",
        timeout=15,
    )


def assignment_message(issue, user, config):
    identifier = f"{issue.project.identifier}-{issue.sequence_id}"
    base = (settings.WEB_URL or settings.APP_BASE_URL).rstrip("/")
    fields = {
        "编号": identifier,
        "标题": issue.name,
        "负责人": user.display_name or user.email,
        "项目": issue.project.name,
        "截止日期": str(issue.target_date or "未设置"),
        "链接": f"{base}/{issue.project.workspace.slug}/browse/{identifier}",
    }

    def render(key):
        return re.sub(r"\{([^{}]+)\}", lambda m: fields.get(m[1], m[0]), config[key] or ASSIGNMENT_DEFAULTS[key])

    return EmailMultiAlternatives(
        subject=remove_unwanted_characters(render("CARD_MAIL_SUBJECT")),
        body=render("CARD_MAIL_BODY"),
        from_email=settings.CARD_EMAIL_FROM,
        to=[user.email],
        connection=card_connection(),
    )


@shared_task(autoretry_for=(SMTPException, OSError), retry_backoff=60, max_retries=3)
def deliver_assignment(log_id):
    if not settings.CARD_SMTP_HOST:
        return
    lock = f"assignment-email:{log_id}"
    if not acquire_lock(lock):
        return
    try:
        log = EmailNotificationLog.objects.filter(
            pk=log_id, entity="assignment", processed_at__isnull=True, sent_at__isnull=True
        ).first()
        if not log:
            return
        relation = (
            IssueAssignee.objects.select_related("assignee", "issue__project__workspace")
            .filter(
                issue_id=log.entity_identifier,
                assignee_id=log.receiver_id,
                issue__deleted_at__isnull=True,
                issue__is_draft=False,
                assignee__is_active=True,
                assignee__is_bot=False,
            )
            .first()
        )
        config = assignment_config(relation.project_id) if relation else None
        if (
            not relation
            or not relation.assignee.email
            or config["CARD_MAIL_ENABLED"] != "1"
            or not ProjectMember.objects.filter(
                project_id=relation.project_id, member_id=log.receiver_id, is_active=True, role__gte=15
            ).exists()
        ):
            log.processed_at = timezone.now()
            log.save(update_fields=["processed_at"])
            return
        try:
            if not assignment_message(relation.issue, relation.assignee, config).send():
                raise SMTPException("Assignment email not accepted")
        except (SMTPException, OSError):
            if deliver_assignment.request.retries >= 3:
                log.processed_at = timezone.now()
                log.save(update_fields=["processed_at"])
            raise
        log.sent_at = log.processed_at = timezone.now()
        log.save(update_fields=["sent_at", "processed_at"])
    finally:
        release_lock(lock)
