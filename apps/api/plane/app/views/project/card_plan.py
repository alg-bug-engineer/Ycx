# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.contrib.postgres.expressions import ArraySubquery
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from plane.app.views.base import BaseAPIView
from plane.db.models import Issue, IssueAssignee, ProjectMember, WorkspaceMember
from plane.db.models.issue import CardPlan, CardRun, IssueRelation
from plane.utils.daily_report import REPORT_ZONE


class PlanForm(serializers.ModelSerializer):
    frequency = serializers.ChoiceField(choices=["", "daily", "weekdays", "weekly", "monthly"])
    target = serializers.IntegerField(min_value=1, max_value=1000000)
    skip = serializers.ListField(child=serializers.DateField(), max_length=366, default=list)

    class Meta:
        model = CardPlan
        fields = ("frequency", "starts", "ends", "generate", "deadline", "target", "skip")

    def validate(self, data):
        if data["frequency"]:
            if not all(data.get(k) for k in ("starts", "ends", "generate", "deadline")):
                raise serializers.ValidationError("请填写完整日期和时间")
            if data["starts"] > data["ends"] or data["generate"] >= data["deadline"]:
                raise serializers.ValidationError("请检查日期和生成、截止时间的顺序")
        return data


class CardPlanEndpoint(BaseAPIView):
    def scope(self, request, slug, project_id):
        members = WorkspaceMember.objects.filter(
            workspace__slug=slug, member=request.user, is_active=True, role__gte=15
        )
        if (
            not members.exists()
            or not ProjectMember.objects.filter(
                project_id=project_id,
                workspace__slug=slug,
                member=request.user,
                is_active=True,
                role__gte=15,
                project__deleted_at=None,
                project__archived_at=None,
            ).exists()
        ):
            raise PermissionDenied
        return Issue.issue_objects.filter(project_id=project_id, workspace__slug=slug)

    def get(self, request, slug, project_id, issue_id=None):
        issues = self.scope(request, slug, project_id)
        if not issue_id:
            if request.query_params.get("appearance") == "1":
                plans = issues.filter(card_plan__isnull=False).values_list(
                    "pk", "card_plan__category", "card_plan__frequency"
                )
                meta = {
                    str(pk): {"category": category, "frequency": freq, "run": False} for pk, category, freq in plans
                }
                for pk in CardRun.objects.filter(issue__in=issues).values_list("pk", flat=True):
                    meta.setdefault(str(pk), {"category": "", "frequency": ""})["run"] = True
                return Response(meta)
            owners = IssueAssignee.objects.filter(issue_id=OuterRef("pk"), project_id=project_id).values("assignee_id")
            relations = IssueRelation.objects.filter(
                project_id=project_id,
                relation_type="blocked_by",
                issue__deleted_at=None,
                related_issue__deleted_at=None,
            )
            rows = (
                issues.exclude(state__group__in=["completed", "cancelled"])
                .annotate(
                    owners=ArraySubquery(owners),
                    blocking=Exists(relations.filter(related_issue_id=OuterRef("pk"))),
                    blocked=Exists(relations.filter(issue_id=OuterRef("pk"))),
                )
                .order_by("-sequence_id")
                .values(
                    "id",
                    "owners",
                    "parent_id",
                    "sequence_id",
                    "name",
                    "state__group",
                    "card_plan__category",
                    "blocking",
                    "blocked",
                )
            )
            return Response(list(rows))
        card = get_object_or_404(issues, id=issue_id)
        run = getattr(card, "card_run", None)
        if run:
            return Response({"actual": run.actual, "target": run.target, "due": run.due})
        plan = getattr(card, "card_plan", None)
        runs = (
            CardRun.objects.filter(plan_id=issue_id, issue__in=issues).select_related("issue__state").order_by("-day")
        )
        history = []
        now = timezone.now()
        for row in runs:
            done = row.issue.state.group == "completed" and row.actual >= row.target
            late = (row.issue.completed_at or now) > row.due
            history.append(
                {
                    "day": row.day,
                    "actual": row.actual,
                    "target": row.target,
                    "number": row.issue.sequence_id,
                    "status": "已取消"
                    if row.issue.state.group == "cancelled"
                    else ("晚交" if late else "达标")
                    if done
                    else ("逾期" if late else "待验收"),
                }
            )
        return Response(
            {
                "plan": PlanForm(plan).data if plan and plan.frequency else None,
                "starts": card.start_date or timezone.localdate(timezone=REPORT_ZONE),
                "ends": card.target_date,
                "history": history,
            }
        )

    @transaction.atomic
    def put(self, request, slug, project_id, issue_id):
        card = get_object_or_404(self.scope(request, slug, project_id).select_for_update(of=("self",)), id=issue_id)
        if "category" in request.data:
            category = serializers.CharField(max_length=32, allow_blank=True).run_validation(request.data["category"])
            CardPlan.objects.update_or_create(issue=card, defaults={"category": category})
        elif "actual" in request.data:
            run = get_object_or_404(CardRun, issue=card)
            if card.state.group in ("completed", "cancelled"):
                raise serializers.ValidationError("请先重新打开卡片")
            run.actual = serializers.IntegerField(min_value=0, max_value=1000000).run_validation(request.data["actual"])
            run.save(update_fields=["actual"])
        else:
            if hasattr(card, "card_run"):
                raise serializers.ValidationError("周期子卡不能再次重复")
            if not ProjectMember.objects.filter(
                project_id=project_id, member=request.user, is_active=True, role=20
            ).exists():
                raise PermissionDenied
            form = PlanForm(data=request.data)
            form.is_valid(raise_exception=True)
            CardPlan.objects.update_or_create(issue=card, defaults=form.validated_data)
        return Response({"saved": True})
