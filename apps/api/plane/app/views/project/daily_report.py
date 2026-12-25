# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import json

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response

from plane.app.permissions.project import ProjectAdminPermission
from plane.app.views.base import BaseAPIView
from plane.bgtasks.daily_report_task import report_mail_ready
from plane.db.models import EmailNotificationLog, Project, WorkspaceMember
from plane.license.models import InstanceConfiguration
from plane.utils.daily_report import (
    REPORT_CATEGORY,
    REPORT_PREFIX,
    REPORT_ZONE,
    build_report,
    report_members,
    report_settings,
    report_text,
)
from plane.utils.llm import daily_report_ai_ready


class DailyReportSettings(serializers.Serializer):
    summary_enabled = serializers.BooleanField()
    summary_time = serializers.RegexField(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    recipients = serializers.ListField(child=serializers.UUIDField())
    personal_enabled = serializers.BooleanField()
    personal_time = serializers.RegexField(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")

    def validate(self, attrs):
        selected = set(attrs["recipients"])
        if attrs["summary_enabled"] and not selected:
            raise serializers.ValidationError({"recipients": "请至少选择一名汇总收件人。"})
        valid = report_members(self.context["project_id"]).filter(member_id__in=selected)
        if valid.count() != len(selected):
            raise serializers.ValidationError({"recipients": "收件人须为有邮箱的在职项目成员，请刷新后重试。"})
        attrs["recipients"] = sorted(str(pk) for pk in selected)
        return attrs


class DailyReportEndpoint(BaseAPIView):
    permission_classes = [ProjectAdminPermission]

    def get_project(self, request, slug, project_id):
        workspaces = WorkspaceMember.objects.filter(member=request.user, is_active=True, role__gte=15)
        return get_object_or_404(
            Project.objects.select_related("workspace"),
            id=project_id,
            workspace__slug=slug,
            workspace__deleted_at=None,
            archived_at=None,
            workspace_id__in=workspaces.values("workspace_id"),
        )

    def get(self, request, slug, project_id):
        project = self.get_project(request, slug, project_id)
        if "preview" in request.query_params:
            day = timezone.localdate(timezone=REPORT_ZONE)
            return Response({"text": report_text(build_report(project, day))})
        if "history" in request.query_params:
            page = serializers.IntegerField(min_value=1, max_value=1000000).run_validation(
                request.query_params["history"]
            )
            offset = (page - 1) * 20
            logs = (
                EmailNotificationLog.objects.filter(entity="daily_report", entity_identifier=project_id)
                .select_related("receiver")
                .order_by("-created_at", "-id")
            )
            rows = list(logs[offset : offset + 21])
            return Response(
                {
                    "results": [
                        {
                            "id": row.pk,
                            "day": row.data["day"],
                            "kind": row.entity_name,
                            "name": row.receiver.display_name,
                            "email": row.receiver.email,
                            "status": row.data.get("status", "pending"),
                            "sent_at": row.sent_at,
                        }
                        for row in rows[:20]
                    ],
                    "more": len(rows) > 20,
                }
            )
        members = report_members(project_id).select_related("member").order_by("member__display_name", "member__email")
        return Response(
            {
                "settings": report_settings(project_id),
                "members": [
                    {"id": row.member_id, "name": row.member.display_name, "email": row.member.email} for row in members
                ],
                "ai_ready": daily_report_ai_ready(),
                "mail_ready": report_mail_ready(),
            }
        )

    def put(self, request, slug, project_id):
        self.get_project(request, slug, project_id)
        form = DailyReportSettings(data=request.data, context={"project_id": project_id})
        form.is_valid(raise_exception=True)
        InstanceConfiguration.objects.update_or_create(
            key=f"{REPORT_PREFIX}{project_id}",
            defaults={"category": REPORT_CATEGORY, "value": json.dumps(form.validated_data)},
        )
        return Response(form.validated_data)
