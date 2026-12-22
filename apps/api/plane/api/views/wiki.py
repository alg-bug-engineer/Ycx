# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from pathlib import Path
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.http import StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.utils.http import content_disposition_header
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from plane.api.middleware.api_authentication import APIKeyAuthentication
from plane.api.views.base import BaseAPIView
from plane.app.permissions import ProjectPagePermission
from plane.app.serializers.page import PageDetailSerializer, PageSerializer
from plane.db.models import APIToken, FileAsset, Page, PageVersion, Project, ProjectMember, WorkspaceMember
from plane.settings.storage import S3Storage


class WikiInput(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    description_html = serializers.CharField(max_length=2_000_000)
    access = serializers.ChoiceField(choices=[0, 1], required=False)


class WikiPages(BaseAPIView):
    permission_classes = [ProjectPagePermission]

    def check_permissions(self, request):
        if not request.user.is_authenticated:
            self.permission_denied(request)
        slug = self.kwargs["slug"]
        if not WorkspaceMember.objects.filter(workspace__slug=slug, member=request.user, is_active=True).exists():
            raise PermissionDenied
        if (
            request.auth
            and not APIToken.objects.filter(token=request.auth)
            .filter(Q(workspace__isnull=True) | Q(workspace__slug=slug))
            .exists()
        ):
            raise PermissionDenied
        # Workspace MCP requests target the dedicated team project.
        filters = {"pk": self.kwargs["project_id"]} if "project_id" in self.kwargs else {"identifier": "WIKI"}
        self.project = get_object_or_404(Project, workspace__slug=slug, page_view=True, **filters)
        self.kwargs["project_id"] = self.project.id
        super().check_permissions(request)

    def pages(self):
        pages = Page.objects.filter(
            workspace_id=self.project.workspace_id,
            project_pages__project=self.project,
            project_pages__deleted_at__isnull=True,
        )
        if (
            not self.project.guest_view_all_features
            and ProjectMember.objects.filter(
                project=self.project, member=self.request.user, role=5, is_active=True
            ).exists()
        ):
            return pages.filter(owned_by=self.request.user)
        return pages.filter(Q(owned_by=self.request.user) | Q(access=Page.PUBLIC_ACCESS))

    def get(self, request, slug, project_id=None, page_id=None):
        if page_id:
            return Response(PageDetailSerializer(get_object_or_404(self.pages(), pk=page_id)).data)
        return self.paginate(
            request=request,
            queryset=self.pages().filter(archived_at=None).order_by("-updated_at", "id"),
            on_results=lambda rows: PageSerializer(rows, many=True).data,
        )

    @transaction.atomic
    def post(self, request, slug, project_id=None):
        if any(key not in WikiInput().fields for key in request.data):
            raise ValidationError("仅支持标题、富文本正文和可见范围。")
        data = WikiInput(data=request.data)
        data.is_valid(raise_exception=True)
        fields = dict(data.validated_data)
        html = fields.pop("description_html")
        serializer = PageSerializer(
            data=fields,
            context={
                "project_id": self.project.id,
                "owned_by_id": request.user.id,
                "description_html": html,
                "description_binary": None,
                "description_json": {},
            },
        )
        serializer.is_valid(raise_exception=True)
        page = serializer.save(created_by=request.user, updated_by=request.user)
        return Response(PageDetailSerializer(page).data, status=201)

    @transaction.atomic
    def put(self, request, slug, page_id, project_id=None):
        if not request.data or set(request.data) - {"name", "description_html"}:
            raise ValidationError("只能更新标题和正文。")
        page = get_object_or_404(self.pages().select_for_update(), pk=page_id)
        if page.is_locked or page.archived_at:
            return Response({"error": "文档已锁定或归档。"}, status=409)
        data = WikiInput(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        serializer = PageDetailSerializer(page, data=data.validated_data, partial=True)
        serializer.is_valid(raise_exception=True)
        if "description_html" in data.validated_data or "name" in data.validated_data:
            PageVersion.objects.create(
                page=page,
                workspace_id=page.workspace_id,
                owned_by=request.user,
                description_html=page.description_html,
                description_json=page.description_json,
                description_binary=page.description_binary,
            )
            # The collaborative editor builds a fresh Yjs document from the HTML on next open.
            page.description_binary = None
            page.description_json = {}
        serializer.save(updated_by=request.user)
        return Response(serializer.data)

    patch = put


MEDIA = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".pdf": "application/pdf",
    ".md": "text/plain",
    ".markdown": "text/plain",
    ".html": "text/plain",
    ".htm": "text/plain",
}


class WikiFiles(WikiPages):
    authentication_classes = [APIKeyAuthentication, SessionAuthentication]
    http_method_names = ["get", "post", "head", "options"]

    def files(self, page):
        return FileAsset.objects.filter(
            page=page,
            project=self.project,
            workspace_id=page.workspace_id,
            entity_type="WIKI_FILE",
            is_uploaded=True,
            is_deleted=False,
        )

    def get(self, request, slug, project_id, page_id, file_id=None):
        page = get_object_or_404(self.pages(), pk=page_id)
        if not file_id:
            return Response([{"id": row.id, **row.attributes} for row in self.files(page)])
        row = get_object_or_404(self.files(page), pk=file_id)
        storage = S3Storage()
        params = {"Bucket": storage.aws_storage_bucket_name, "Key": row.asset.name}
        if request.headers.get("Range", "").startswith("bytes="):
            params["Range"] = request.headers["Range"]
        try:
            obj = storage.s3_client.get_object(**params)
        except storage.s3_client.exceptions.ClientError as e:
            if e.response["ResponseMetadata"]["HTTPStatusCode"] == 416:
                return Response(status=416)
            raise
        body = obj["Body"]

        def stream():
            try:
                yield from body.iter_chunks(65536)
            finally:
                body.close()

        response = StreamingHttpResponse(
            stream(), status=206 if "ContentRange" in obj else 200, content_type=row.attributes["type"]
        )
        response["Content-Length"] = obj["ContentLength"]
        response["Accept-Ranges"] = "bytes"
        if "ContentRange" in obj:
            response["Content-Range"] = obj["ContentRange"]
        response["Content-Disposition"] = content_disposition_header("download" in request.GET, row.attributes["name"])
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        return response

    def post(self, request, slug, project_id, page_id):
        page = get_object_or_404(self.pages(), pk=page_id)
        if page.is_locked or page.archived_at:
            raise PermissionDenied
        upload = request.FILES.get("file")
        suffix = Path(upload.name).suffix.lower() if upload else ""
        if suffix not in MEDIA or not 0 < upload.size <= 100 * 1024 * 1024:
            raise ValidationError("请选择支持的文件格式，单个文件最大 100 MB。")
        if MEDIA[suffix] == "text/plain" and upload.size > 2_000_000:
            raise ValidationError("文本附件最大 2 MB。")
        storage = S3Storage()
        key = f"{page.workspace_id}/wiki/{page.id}/{uuid4().hex}{suffix}"
        storage.s3_client.upload_fileobj(
            upload, storage.aws_storage_bucket_name, key, ExtraArgs={"ContentType": MEDIA[suffix]}
        )
        try:
            row = FileAsset.objects.create(
                asset=key,
                workspace_id=page.workspace_id,
                project=self.project,
                page=page,
                entity_type="WIKI_FILE",
                entity_identifier=str(page.id),
                is_uploaded=True,
                size=upload.size,
                created_by=request.user,
                updated_by=request.user,
                attributes={"name": upload.name, "type": MEDIA[suffix], "size": upload.size},
            )
        except Exception:
            storage.s3_client.delete_object(Bucket=storage.aws_storage_bucket_name, Key=key)
            raise
        return Response({"id": row.id, **row.attributes}, status=201)
