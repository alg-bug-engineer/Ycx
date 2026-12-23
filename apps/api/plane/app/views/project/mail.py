# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import json

from rest_framework import serializers
from rest_framework.response import Response

from plane.app.permissions.project import ProjectAdminPermission
from plane.app.views.base import BaseAPIView
from plane.license.models import InstanceConfiguration
from plane.utils.assignment_mail import assignment_config, project_mail_key


class ProjectMailSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()
    subject = serializers.CharField(max_length=200)
    body = serializers.CharField(max_length=5000)

    def validate_subject(self, value):
        if "\r" in value or "\n" in value:
            raise serializers.ValidationError("邮件主题不能换行")
        return value


class ProjectMailEndpoint(BaseAPIView):
    permission_classes = [ProjectAdminPermission]

    def get(self, request, slug, project_id):
        override = (
            InstanceConfiguration.objects.filter(key=project_mail_key(project_id))
            .values_list("value", flat=True)
            .first()
        )
        config = json.loads(override) if override else assignment_config()
        return Response(
            {
                "inherited": not override,
                "enabled": config["CARD_MAIL_ENABLED"] == "1",
                "subject": config["CARD_MAIL_SUBJECT"],
                "body": config["CARD_MAIL_BODY"],
            }
        )

    def put(self, request, slug, project_id):
        serializer = ProjectMailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        config = {
            "CARD_MAIL_ENABLED": "1" if data["enabled"] else "0",
            "CARD_MAIL_SUBJECT": data["subject"],
            "CARD_MAIL_BODY": data["body"],
        }
        InstanceConfiguration.objects.update_or_create(
            key=project_mail_key(project_id),
            defaults={"category": "PROJECT_MAIL", "value": json.dumps(config, ensure_ascii=False)},
        )
        return self.get(request, slug, project_id)

    def delete(self, request, slug, project_id):
        InstanceConfiguration.objects.filter(key=project_mail_key(project_id)).update(value=None)
        return self.get(request, slug, project_id)
