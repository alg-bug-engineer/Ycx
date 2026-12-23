# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from datetime import date
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from plane.api.middleware.api_authentication import APIKeyAuthentication
from plane.authentication.session import BaseSessionAuthentication
from plane.db.models import APIToken, Issue, IssueActivity, IssueAssignee, ProjectMember, WorkspaceMember
from plane.db.models.issue import DeliveryEntry
from .base import BaseAPIView


def owner_history(activities, assignments):
    # Roll back reassignments from today's known owners. For a shared update
    # use the owners immediately after that update.
    from itertools import groupby

    owners = {a.assignee_id: a.assignee.display_name for a in assignments}
    snapshots = {}
    for _, group in groupby(reversed(activities), key=lambda a: a.epoch or a.created_at.timestamp()):
        events = list(group)
        for event in events:
            if event.field == "target_date":
                snapshots[event.id] = list(owners.values())
        for event in events:
            if event.field == "assignees":
                if event.new_identifier:
                    owners.pop(event.new_identifier, None)
                if event.old_identifier:
                    owners[event.old_identifier] = event.old_value
    return snapshots


def timeline(events, current):
    first = previous = last = None
    changes = []
    for event in events:
        try:
            before, after = [date.fromisoformat(v) if v else None for v in (event.old_value, event.new_value)]
        except ValueError:
            return None, None
        if changes and previous != before:
            return None, None
        first = first or before or after
        last = before or last
        days = max(0, (after - last).days) if after and last else 0
        changes.append(
            dict(
                id=event.id,
                before=before,
                after=after,
                days=days,
                actor=event.actor.display_name if event.actor else None,
                at=event.created_at,
            )
        )
        previous = after
        last = after or last
    if previous != current or not changes:
        return None, None
    return first, changes


class EntryInput(serializers.Serializer):
    issue = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=["actual", "estimate", "reason"])
    minutes = serializers.IntegerField(min_value=0, max_value=600000, required=False)
    day = serializers.DateField(required=False)
    activity = serializers.UUIDField(required=False)
    note = serializers.CharField(max_length=500, required=False)


class DeliveryView(BaseAPIView):
    authentication_classes = [APIKeyAuthentication, BaseSessionAuthentication]

    def cards(self, request, slug):
        if not WorkspaceMember.objects.filter(
            workspace__slug=slug, member=request.user, is_active=True, role__gte=15
        ).exists():
            raise PermissionDenied
        if (
            request.auth
            and not APIToken.objects.filter(token=request.auth)
            .filter(Q(workspace__isnull=True) | Q(workspace__slug=slug))
            .exists()
        ):
            raise PermissionDenied
        projects = ProjectMember.objects.filter(workspace__slug=slug, member=request.user, is_active=True, role__gte=15)
        return Issue.issue_objects.filter(
            workspace__slug=slug, project__deleted_at=None, project_id__in=projects.values("project_id")
        ).exclude(state__group="cancelled")

    def post(self, request, slug):
        form = EntryInput(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        issue = get_object_or_404(self.cards(request, slug), id=data["issue"])
        kind = data["kind"]
        today = timezone.localdate()
        lookup = dict(issue=issue, kind=kind)
        values = dict(author=request.user, day=today)
        if kind == "reason":
            event = get_object_or_404(IssueActivity, pk=data.get("activity"), issue=issue, field="target_date")
            if not data.get("note"):
                raise ValidationError("请输入原因")
            lookup.update(activity=event)
            values.update(note=data["note"])
        else:
            if "minutes" not in data:
                raise ValidationError("缺少工时")
            values.update(minutes=data["minutes"])
            if kind == "actual":
                day = data.get("day", today)
                if day > today or data["minutes"] > 1440:
                    raise ValidationError("日期不能晚于今天，单卡每天最多 24 小时")
                lookup.update(day=day, author=request.user)
                values.pop("day")
                values.pop("author")
        DeliveryEntry.objects.update_or_create(**lookup, defaults=values)
        return Response({"saved": True})

    def get(self, request, slug):
        cards = self.cards(request, slug)
        if key := request.query_params.get("card"):
            code, _, number = key.rpartition("-")
            if not number.isascii() or not number.isdigit() or len(number) > 10:
                raise ValidationError("无效卡号")
            cards = cards.filter(project__identifier=code, sequence_id=int(number))
        cards = (
            cards.select_related("project", "state")
            .prefetch_related(
                Prefetch("issue_assignee", queryset=IssueAssignee.objects.select_related("assignee")),
                Prefetch(
                    "issue_activity",
                    queryset=IssueActivity.objects.filter(field__in=["target_date", "assignees"])
                    .select_related("actor")
                    .order_by("created_at", "id"),
                ),
                Prefetch("deliveryentry_set", queryset=DeliveryEntry.objects.select_related("author")),
            )
            .defer("description_html", "description_json", "description_binary", "description_stripped")
        )
        today = timezone.localdate()
        rows = []
        for item in cards.order_by("-updated_at"):
            activities = sorted(item.issue_activity.all(), key=lambda a: a.epoch or a.created_at.timestamp())
            owners = owner_history(activities, item.issue_assignee.all())
            first, events = timeline((a for a in activities if a.field == "target_date"), item.target_date)
            done = timezone.localdate(item.completed_at) if item.completed_at else None
            entries = item.deliveryentry_set.all()
            reasons = {e.activity_id: e for e in entries if e.kind == "reason"}
            for event in events or []:
                event["owners"] = owners[event["id"]]
                if reason := reasons.get(event["id"]):
                    event.update(reason=reason.note, editor=reason.author.display_name)
            rows.append(
                dict(
                    id=item.id,
                    card=f"{item.project.identifier}-{item.sequence_id}",
                    title=item.name,
                    project=item.project_id,
                    code=item.project.identifier,
                    owners=[dict(id=a.assignee_id, name=a.assignee.display_name) for a in item.issue_assignee.all()],
                    first=first,
                    due=item.target_date,
                    done=done,
                    events=events,
                    delays=sum(e["days"] > 0 for e in events) if events is not None else None,
                    days=sum(e["days"] for e in events) if events is not None else None,
                    late=max(0, ((done or today) - item.target_date).days) if item.target_date else None,
                    original_late=max(0, ((done or today) - first).days) if first else None,
                    estimate=next((e.minutes for e in entries if e.kind == "estimate"), None),
                    logs=[
                        dict(day=e.day, minutes=e.minutes, id=e.author_id, name=e.author.display_name)
                        for e in entries
                        if e.kind == "actual"
                    ],
                )
            )
        return Response(dict(today=today, user=request.user.id, rows=rows))
