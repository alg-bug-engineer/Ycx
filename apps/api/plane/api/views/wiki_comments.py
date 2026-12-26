# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from plane.api.views.wiki_apps import WikiBase
from plane.db.models import Page, WikiComment


class CommentInput(serializers.Serializer):
    anchor = serializers.RegexField(r"^wiki-block-[0-9]{1,9}-[a-f0-9]{8}$")
    block_id = serializers.UUIDField(allow_null=True, required=False)
    body = serializers.CharField(max_length=4000)


class WikiComments(WikiBase):
    def document(self, page_id, *, editing=False):
        pages = Page.objects.filter(
            project_pages__project=self.project,
            project_pages__deleted_at=None,
            workspace_id=self.project.workspace_id,
        )
        own = Q(owned_by=self.request.user)
        pages = pages.filter(own if self.owner_only else own | Q(access=Page.PUBLIC_ACCESS))
        if editing:
            pages = pages.select_for_update(of=("self",))
        return get_object_or_404(pages, pk=page_id)

    def info(self, entry):
        return {
            "id": str(entry.id),
            "anchor": entry.anchor,
            "block_id": str(entry.block_id) if entry.block_id else "",
            "author": entry.author.display_name,
            "created_at": entry.created_at,
            "body": entry.body,
            "mine": entry.author_id == self.request.user.id,
        }

    def get(self, request, slug, page_id):
        page = self.document(page_id)
        rows = WikiComment.objects.filter(page=page, project=self.project).select_related("author")
        return Response([self.info(row) for row in rows])

    @transaction.atomic
    def post(self, request, slug, page_id):
        self.check_membership(request, lock=True)
        page = self.document(page_id, editing=True)
        if not self.can_import or page.archived_at or page.is_locked:
            raise PermissionDenied
        data = CommentInput(data=request.data)
        data.is_valid(raise_exception=True)
        row = WikiComment.objects.create(project=self.project, page=page, author=request.user, **data.validated_data)
        return Response(self.info(row), status=201)
