# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Third party imports
from rest_framework import status
from rest_framework.response import Response

# Module imports
from plane.app.permissions import ROLE
from plane.app.views.base import BaseAPIView
from plane.db.models import Page, ProjectPage


class PageLiveAccessEndpoint(BaseAPIView):
    """Tell the live server whether the session user may open a page's collaboration socket.

    Hocuspocus loads a document once and hands it to every later connection without fetching
    it again, so the live server asks here on every connection with the user's own cookie.
    The rules mirror ProjectPagePermission: an active project member, only the owner for a
    private page, and guests only reach their own pages unless the project enables
    guest_view_all_features. A denial is always a 404 so it never confirms the page exists.

    Locked and archived pages remain readable. A restored page requires a new room
    identified by live_revision, including when a disconnected editor reconnects.
    """

    def get(self, request, slug, page_id):
        action = request.query_params.get("action")
        if action not in ("view", "edit"):
            return Response({"error": "action must be view or edit"}, status=status.HTTP_400_BAD_REQUEST)

        links = ProjectPage.objects.filter(
            page_id=page_id,
            workspace__slug=slug,
            workspace__deleted_at__isnull=True,
            workspace__workspace_member__member=request.user,
            workspace__workspace_member__is_active=True,
            workspace__workspace_member__deleted_at__isnull=True,
            deleted_at__isnull=True,
            page__workspace__slug=slug,
            page__deleted_at__isnull=True,
            project__workspace__slug=slug,
            project__deleted_at__isnull=True,
            project__archived_at__isnull=True,
            project__page_view=True,
            project__project_projectmember__member=request.user,
            project__project_projectmember__is_active=True,
            project__project_projectmember__deleted_at__isnull=True,
        ).values(
            "project_id",
            "project__identifier",
            "project__project_projectmember__role",
            "project__guest_view_all_features",
            "page__owned_by_id",
            "page__access",
            "page__is_locked",
            "page__archived_at",
            "page__live_revision",
        )

        read_only_link = None
        for link in links:
            is_owner = link["page__owned_by_id"] == request.user.id
            guest = link["project__project_projectmember__role"] == ROLE.GUEST.value
            if not is_owner and (
                link["page__access"] == Page.PRIVATE_ACCESS or (guest and not link["project__guest_view_all_features"])
            ):
                continue
            read_only = (not is_owner and guest) or link["page__is_locked"] or link["page__archived_at"] is not None
            payload = {"project_id": str(link["project_id"])}
            if link["project__identifier"] == "WIKI":
                payload["wiki"] = True
            if link["page__live_revision"]:
                payload["live_revision"] = str(link["page__live_revision"])
            if action == "edit":
                if read_only:
                    continue
                return Response(payload)
            payload["read_only"] = read_only
            if read_only:
                # a page linked to several projects: keep looking for a link that allows editing
                read_only_link = read_only_link or payload
                continue
            return Response(payload)

        if read_only_link:
            return Response(read_only_link)
        return Response({"error": "Page not found"}, status=status.HTTP_404_NOT_FOUND)
