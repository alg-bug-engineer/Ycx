# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Placement under a locked project. The caller runs in transaction.atomic."""

import math

from rest_framework import serializers
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError

from plane.db.models import Page, Project, ProjectMember, WorkspaceMember


class PlacementConflict(APIException):
    status_code = 409
    default_detail = {"error": "目录已经变化，请刷新后重试。"}


class Position(serializers.Serializer):
    before_id = serializers.UUIDField(required=False, allow_null=True)
    expected_parent = serializers.UUIDField(required=False, allow_null=True)
    expected_sort_order = serializers.FloatField(required=False)


def lock_directory(project_id, slug, user):
    project = (
        Project.objects.select_for_update(of=("self",))
        .filter(pk=project_id, workspace__slug=slug, archived_at=None)
        .first()
    )
    if not project or not (
        ProjectMember.objects.filter(project=project, member=user, role__gte=15, is_active=True).exists()
        and WorkspaceMember.objects.filter(workspace_id=project.workspace_id, member=user, is_active=True).exists()
    ):
        raise PermissionDenied
    return project


def placement(project, user, data, validated, page=None):
    args = Position(data=data)
    args.is_valid(raise_exception=True)
    position = args.validated_data
    access = validated.get("access", page.access if page else Page.PUBLIC_ACCESS)
    if page:
        if access != page.access:
            raise ValidationError({"error": "请先单独调整文档可见范围。"})
        if position.get("expected_parent", page.parent_id) != page.parent_id or (
            position.get("expected_sort_order", page.sort_order) != page.sort_order
        ):
            raise PlacementConflict
    pages = Page.objects.filter(
        workspace_id=project.workspace_id,
        project_pages__project=project,
        project_pages__deleted_at=None,
        access=access,
        archived_at=None,
    )
    if access != Page.PUBLIC_ACCESS:
        pages = pages.filter(owned_by=user)
    parent = validated.get("parent", page.parent if page else None)
    ancestor = parent.pk if parent else None
    seen = {page.pk} if page else set()
    while ancestor:
        if ancestor in seen:
            raise ValidationError({"parent": "不能把文档移入自身或下级文档。"})
        seen.add(ancestor)
        row = pages.filter(pk=ancestor).values("parent_id", "is_locked").first()
        if not row or (ancestor == parent.pk and row["is_locked"]):
            raise ValidationError({"parent": "目标目录无效或已锁定。"})
        ancestor = row["parent_id"]

    siblings = pages.filter(parent=parent).order_by("sort_order", "id")
    if page:
        siblings = siblings.exclude(pk=page.pk)
    rows = list(siblings.only("id", "sort_order"))
    before = position.get("before_id")
    index = len(rows)
    if before:
        index = next((i for i, row in enumerate(rows) if row.id == before), -1)
        if index == -1:
            raise PlacementConflict
    step = Page.DEFAULT_SORT_ORDER
    left = rows[index - 1].sort_order if index else (rows[0].sort_order - step * 2 if rows else 0)
    right = rows[index].sort_order if index < len(rows) else left + step * 2
    order = (left + right) / 2
    if math.isfinite(order) and left < order < right:
        return order
    # Older projects may have identical values. Renumber only the visible
    # siblings, preserving their relative order and content modification times.
    for i, row in enumerate(rows):
        row.sort_order = step * (i + 1 + int(i >= index))
    Page.objects.bulk_update(rows, ["sort_order"], batch_size=250)
    return step * (index + 1)
