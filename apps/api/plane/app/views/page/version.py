# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from uuid import uuid4

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.response import Response

# Module imports
from plane.bgtasks.page_transaction_task import page_transaction
from plane.db.models import Page, PageVersion
from plane.utils.page_versions import snapshot_page
from ..base import BaseAPIView
from plane.app.serializers import PageDetailSerializer, PageVersionSerializer, PageVersionDetailSerializer
from plane.app.permissions import ProjectPagePermission


class RestoreInput(serializers.Serializer):
    expected_updated_at = serializers.DateTimeField()


class PageVersionEndpoint(BaseAPIView):
    permission_classes = [ProjectPagePermission]

    @transaction.atomic
    def post(self, request, slug, project_id, page_id, pk=None):
        if not pk:
            return self.http_method_not_allowed(request)
        data = RestoreInput(data=request.data)
        data.is_valid(raise_exception=True)
        page = get_object_or_404(
            Page.objects.select_for_update(of=("self",)),
            workspace__slug=slug,
            project_pages__project_id=project_id,
            project_pages__deleted_at__isnull=True,
            pk=page_id,
        )
        self.check_permissions(request)
        if page.is_locked or page.archived_at:
            return Response({"error": "页面已锁定或归档，无法恢复。"}, status=status.HTTP_409_CONFLICT)
        if page.updated_at != data.validated_data["expected_updated_at"]:
            return Response({"error": "页面已更新，请刷新后重新核对版本。"}, status=status.HTTP_409_CONFLICT)

        version = get_object_or_404(PageVersion, pk=pk, page=page, workspace_id=page.workspace_id)
        old_html = page.description_html
        serializer = PageDetailSerializer(
            page, data={"description_html": version.description_html or "<p></p>"}, partial=True
        )
        serializer.is_valid(raise_exception=True)
        snapshot_page(page, request.user.pk, force=True)
        # Preserve the current title and permissions. Old Yjs state embeds the
        # old title and can merge with pending edits, so rebuild from clean HTML.
        serializer.save(description_binary=None, description_json={}, live_revision=uuid4())
        transaction.on_commit(
            lambda: page_transaction.delay(
                page_id=page_id, old_description_html=old_html, new_description_html=page.description_html
            ),
            robust=True,
        )
        return Response(serializer.data)

    def get(self, request, slug, project_id, page_id, pk=None):
        # Check if pk is provided
        if pk:
            # Return a single page version. Scope to an *active* ProjectPage link
            # for the URL project so a page belonging to (or removed from)
            # another project cannot be read via this endpoint (GHSA-g49r /
            # GHSA-ghcr). The active-link partial-unique constraint keeps the
            # join to a single row; distinct() is a defensive guard so the
            # page__project_pages join can never make get() raise
            # MultipleObjectsReturned (a 500).
            page_version = (
                PageVersion.objects.filter(
                    workspace__slug=slug,
                    page__project_pages__project_id=project_id,
                    page__project_pages__deleted_at__isnull=True,
                    page_id=page_id,
                    pk=pk,
                )
                .distinct()
                .get()
            )
            # Serialize the page version
            serializer = PageVersionDetailSerializer(page_version)
            return Response(serializer.data, status=status.HTTP_200_OK)
        # Return all page versions scoped to an active ProjectPage link for the
        # URL project (defense in depth).
        page_versions = PageVersion.objects.filter(
            workspace__slug=slug,
            page__project_pages__project_id=project_id,
            page__project_pages__deleted_at__isnull=True,
            page_id=page_id,
        )
        # Serialize the page versions
        serializer = PageVersionSerializer(page_versions, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)
