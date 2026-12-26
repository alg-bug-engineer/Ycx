# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Capture the previous document while the caller holds the page row lock."""

from datetime import timedelta

from django.utils import timezone

from plane.db.models import Page, PageVersion


def snapshot_page(page: Page, actor_id, *, force: bool = False) -> None:
    versions = PageVersion.objects.filter(page=page).order_by("-created_at")
    # Keep the first pre-edit state in each ten-minute editing window. Never
    # overwrite an existing snapshot, especially one taken just before a restore.
    if not force:
        latest = versions.only("owned_by_id", "created_at").first()
        if latest and latest.owned_by_id == actor_id and timezone.now() - latest.created_at < timedelta(minutes=10):
            return
    PageVersion.objects.create(
        workspace_id=page.workspace_id,
        page=page,
        owned_by_id=actor_id,
        description_html=page.description_html,
        description_json=page.description_json,
        description_binary=page.description_binary,
    )
    expired = list(versions.values_list("pk", flat=True)[20:])
    if expired:
        PageVersion.objects.filter(pk__in=expired).delete()
