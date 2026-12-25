# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import calendar
import logging
from datetime import datetime

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from plane.db.models import Issue, IssueAssignee, State
from plane.db.models.issue import CardPlan, CardRun
from plane.utils.daily_report import REPORT_ZONE, report_members


def scheduled(plan, now):
    day = now.date()
    if not plan.frequency or not plan.starts <= day <= plan.ends or day in plan.skip or now.time() < plan.generate:
        return False
    return {
        "daily": True,
        "weekdays": day.weekday() < 5,
        "weekly": day.weekday() == plan.starts.weekday(),
        "monthly": day.day == min(plan.starts.day, calendar.monthrange(day.year, day.month)[1]),
    }[plan.frequency]


@transaction.atomic
def generate_card(pk, now):
    parent = (
        Issue.issue_objects.select_for_update(of=("self",))
        .filter(id=pk, project__deleted_at=None, workspace__deleted_at=None)
        .exclude(state__group__in=["completed", "cancelled"])
        .first()
    )
    if not parent:
        return
    plan = CardPlan.objects.select_for_update().get(pk=pk)
    day = now.date()
    if not scheduled(plan, now) or plan.runs.filter(day=day).exists():
        return
    states = State.objects.filter(project=parent.project, is_triage=False)
    state = states.filter(group="unstarted").first() or states.filter(group__in=["backlog", "started"]).first()
    if not state:
        return
    child = Issue(
        project=parent.project,
        parent=parent,
        state=state,
        start_date=day,
        target_date=day,
        name=f"{day} · {parent.name}"[:255],
        priority=parent.priority,
        description_html=f"<p>本期目标 {plan.target}，北京时间 {plan.deadline:%H:%M} 前登记完成量并提交结果。</p>",
    )
    child.save(created_by_id=parent.created_by_id)
    for member in report_members(parent.project_id).filter(
        member_id__in=IssueAssignee.objects.filter(issue=parent).values("assignee_id")
    ):
        IssueAssignee.objects.create(project=parent.project, issue=child, assignee_id=member.member_id)
    if plan.category:
        CardPlan.objects.create(issue=child, category=plan.category)
    CardRun.objects.create(
        issue=child,
        plan=plan,
        day=day,
        target=plan.target,
        due=datetime.combine(day, plan.deadline, tzinfo=REPORT_ZONE),
    )


@shared_task
def dispatch_card_plans():
    now = timezone.localtime(timezone.now(), REPORT_ZONE)
    ids = (
        CardPlan.objects.filter(starts__lte=now.date(), ends__gte=now.date(), generate__lte=now.time())
        .exclude(frequency="")
        .exclude(runs__day=now.date())
        .values_list("pk", flat=True)
    )
    for pk in ids:
        try:
            generate_card(pk, now)
        except Exception:
            logging.getLogger(__name__).exception("Card generation failed for %s", pk)
