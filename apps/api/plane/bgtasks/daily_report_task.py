# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import json
import logging
from datetime import date, timedelta
from smtplib import SMTPException
from uuid import UUID, uuid5

from celery import shared_task
from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.template.loader import render_to_string
from django.utils import timezone

from plane.bgtasks.email_notification_task import card_connection, remove_unwanted_characters
from plane.db.models import EmailNotificationLog
from plane.license.models import InstanceConfiguration
from plane.license.utils.instance_value import get_email_configuration
from plane.settings.redis import redis_instance
from plane.utils.daily_report import (
    REPORT_CATEGORY,
    REPORT_PREFIX,
    REPORT_TYPES,
    REPORT_ZONE,
    ai_facts,
    build_report,
    day_window,
    personal_assignments,
    report_members,
    report_settings,
    report_text,
)
from plane.utils.llm import summarize_daily_report

logger = logging.getLogger("plane.worker")


def report_mailbox():
    if settings.CARD_SMTP_HOST:
        return settings.CARD_EMAIL_FROM, card_connection()
    host, username, password, port, tls, ssl, sender = get_email_configuration()
    if not host or not sender:
        raise ValueError("Missing SMTP configuration")
    return sender, get_connection(
        host=host,
        port=int(port),
        username=username,
        password=password,
        use_tls=tls == "1",
        use_ssl=ssl == "1",
        timeout=15,
    )


def report_mail_ready():
    if settings.CARD_SMTP_HOST:
        return bool(settings.CARD_EMAIL_FROM)
    host, *_, sender = get_email_configuration()
    return bool(host and sender)


@shared_task
def dispatch_daily_reports():
    now = timezone.localtime(timezone.now(), REPORT_ZONE)
    rows = InstanceConfiguration.objects.filter(category=REPORT_CATEGORY, key__startswith=REPORT_PREFIX)
    for row in rows:
        if not row.value:
            continue
        config = json.loads(row.value)
        for kind in REPORT_TYPES:
            if not config[f"{kind}_enabled"]:
                continue
            clock = config[f"{kind}_time"]
            hour, minute = map(int, clock.split(":"))
            scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            # The five-minute dispatch window may straddle midnight.
            if scheduled > now:
                scheduled -= timedelta(days=1)
            if now - scheduled >= timedelta(minutes=5):
                continue
            day = scheduled.date()
            project_id = UUID(row.key.removeprefix(REPORT_PREFIX))
            selected = (
                config["recipients"]
                if kind == "summary"
                else personal_assignments(project_id, day).values("assignee_id")
            )
            recipients = report_members(project_id).filter(member_id__in=selected).values_list("member_id", flat=True)
            for member_id in recipients:
                # One durable id per day/type/person, even if the clock changes or Beat runs twice.
                log_id = uuid5(project_id, f"daily-report:{kind}:{member_id}:{day}")
                log, created = EmailNotificationLog.objects.get_or_create(
                    pk=log_id,
                    defaults={
                        "entity": "daily_report",
                        "entity_name": kind,
                        "entity_identifier": project_id,
                        "receiver_id": member_id,
                        "triggered_by_id": row.updated_by_id or row.created_by_id or member_id,
                        "data": {"day": day.isoformat(), "time": clock},
                    },
                )
                # A second sweep can recover a broker outage between log creation and enqueue.
                if created or (
                    not log.processed_at
                    and not log.data.get("retrying")
                    and now - log.created_at >= timedelta(minutes=2)
                ):
                    send_daily_report.delay(str(log_id))


def report_recipient(log):
    project_id = log.entity_identifier
    kind = log.entity_name
    config = report_settings(project_id)
    if not config[f"{kind}_enabled"] or config[f"{kind}_time"] != log.data["time"]:
        return None
    if kind == "summary" and str(log.receiver_id) not in config["recipients"]:
        return None
    return (
        report_members(project_id)
        .filter(member_id=log.receiver_id)
        .select_related("project__workspace", "member")
        .first()
    )


def deliver(log):
    membership = report_recipient(log)
    day = date.fromisoformat(log.data["day"])
    now = timezone.localtime(timezone.now(), REPORT_ZONE)
    # A late evening schedule, queued work or an SMTP retry can cross midnight.
    start, end = day_window(day)
    if not membership or not start <= now < end + timedelta(minutes=30):
        return "skipped"
    personal = log.entity_name == "personal"
    report = build_report(membership.project, day, log.receiver_id if personal else None)
    if personal and not report["cards"]:
        return "skipped"
    sender, connection = report_mailbox()
    if not sender:
        raise ValueError("Missing sender")
    if personal:
        try:
            report["summary"] = summarize_daily_report(ai_facts(report))
        except Exception as exc:
            # A provider failure should not suppress the deterministic card report.
            logger.warning("Daily report summary unavailable (%s)", type(exc).__name__)
        report["fallback"] = not report.get("summary")
        # A user may have left the project while the model was responding.
        membership = report_recipient(log)
        if not membership:
            return "skipped"
    subject = f"【{membership.project.name}】{report['kind']} · {day}"
    message = EmailMultiAlternatives(
        subject=remove_unwanted_characters(subject),
        body=report_text(report),
        from_email=sender,
        to=[membership.member.email],
        connection=connection,
    )
    message.attach_alternative(render_to_string("emails/notifications/daily-report.html", report), "text/html")
    if not message.send():
        raise SMTPException("Daily report was not accepted")
    return "fallback" if report.get("fallback") else "sent"


@shared_task(bind=True, max_retries=3)
def send_daily_report(self, log_id):
    lock = redis_instance().lock(f"daily-report:{log_id}", timeout=300, blocking=False)
    if not lock.acquire():
        return
    try:
        log = EmailNotificationLog.objects.filter(
            pk=log_id, entity="daily_report", processed_at=None, sent_at=None
        ).first()
        if not log:
            return
        try:
            status = deliver(log)
        except (OSError, SMTPException) as exc:
            logger.warning("Daily report %s failed (%s)", log_id, type(exc).__name__)
            if self.request.retries < self.max_retries:
                EmailNotificationLog.objects.filter(pk=log_id).update(data={**log.data, "retrying": True})
                raise self.retry(countdown=30 * 2**self.request.retries)
            status = "failed"
        except Exception as exc:
            logger.error("Cannot prepare daily report %s (%s)", log_id, type(exc).__name__)
            status = "failed"
        now = timezone.now()
        log.data.pop("retrying", None)
        EmailNotificationLog.objects.filter(pk=log_id).update(
            processed_at=now,
            sent_at=now if status in ("sent", "fallback") else None,
            data={**log.data, "status": status},
        )
    finally:
        if lock.owned():
            lock.release()
