# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Team Wiki: owner-only previews, atomic releases and permission-scoped answers."""

import gzip
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, Max, Q, Subquery
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from plane.api.middleware.api_authentication import APIKeyAuthentication
from plane.api.views.base import BaseAPIView
from plane.app.permissions import ROLE
from plane.bgtasks.recent_visited_task import recent_visited_task
from plane.db.models import IssueAssignee, Page, ProjectMember, UserRecentVisit, WikiApplicationVersion, WorkspaceMember
from plane.utils.wiki_answers import answer_question, issue_references
from plane.utils.wiki_documents import page_terms
from plane.utils.wiki_package import MAX_UPLOAD, parse_package
from plane.utils.wiki_project_sources import ProjectSources

PREVIEW_TTL = timedelta(minutes=30)
HOME_LIMIT = 6


class PreviewInput(serializers.Serializer):
    file = serializers.FileField()
    app_id = serializers.UUIDField(required=False)


class PublishInput(serializers.Serializer):
    version = serializers.UUIDField()
    title = serializers.CharField(max_length=150)
    is_private = serializers.BooleanField()


class QuestionInput(serializers.Serializer):
    question = serializers.CharField(max_length=500)
    scope = serializers.ChoiceField(choices=("all", "wiki", "project"), default="all")
    project_id = serializers.UUIDField(required=False)
    issue_id = serializers.UUIDField(required=False)
    generate = serializers.BooleanField(default=True)


class WikiConflict(APIException):
    status_code = 409
    default_detail = {"error": "资料版本或访问权限已变化，请重新查询。"}


class WikiThrottle(UserRateThrottle):
    rate = "30/min"
    scope = "wiki-app"


class WikiBase(BaseAPIView):
    authentication_classes = [APIKeyAuthentication, SessionAuthentication]
    renderer_classes = [JSONRenderer]

    def get_throttles(self):
        limits = super().get_throttles()
        return [*limits, WikiThrottle()] if self.request.method == "POST" else limits

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response.omit_api_log_content = True
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    def check_permissions(self, request):
        super().check_permissions(request)
        self.check_membership(request)

    def check_membership(self, request, *, lock=False):
        slug = self.kwargs["slug"]
        workspaces = WorkspaceMember.objects.all()
        projects = ProjectMember.objects.select_related("project")
        if lock:
            workspaces = workspaces.select_for_update(of=("self",))
            projects = projects.select_for_update(of=("self",))
        workspace_role = (
            workspaces.filter(
                member=request.user,
                workspace__slug=slug,
                workspace__deleted_at=None,
                is_active=True,
                role__gte=ROLE.GUEST.value,
            )
            .values_list("role", flat=True)
            .first()
        )
        if workspace_role is None:
            raise PermissionDenied
        self.membership = get_object_or_404(
            projects,
            member=request.user,
            workspace__slug=slug,
            project__workspace__slug=slug,
            project__identifier="WIKI",
            project__page_view=True,
            project__deleted_at=None,
            project__archived_at=None,
            is_active=True,
            role__gte=ROLE.GUEST.value,
        )
        self.project = self.membership.project
        self.can_import = min(workspace_role, self.membership.role) >= ROLE.MEMBER.value
        self.owner_only = not self.can_import and not self.project.guest_view_all_features

    def versions(self):
        return WikiApplicationVersion.objects.filter(project=self.project).defer("source", "terms", "html_gzip")

    def visible(self):
        rows = self.versions().filter(current=True)
        mine = Q(owner=self.request.user)
        return rows.filter(mine if self.owner_only else mine | Q(is_private=False))

    def pages(self):
        pages = Page.objects.filter(
            workspace_id=self.project.workspace_id,
            project_pages__project=self.project,
            project_pages__deleted_at=None,
            archived_at=None,
        )
        mine = Q(owned_by=self.request.user)
        return pages.filter(mine if self.owner_only else mine | Q(access=Page.PUBLIC_ACCESS))

    def preview(self, version, *, lock=False):
        rows = self.versions().filter(
            pk=version,
            owner=self.request.user,
            published_at=None,
            created_at__gte=timezone.now() - PREVIEW_TTL,
        )
        if not self.can_import:
            raise PermissionDenied
        return get_object_or_404(rows.select_for_update() if lock else rows)

    def info(self, row):
        return {
            "id": str(row.app_id),
            "version": str(row.id),
            "project_id": str(row.project_id),
            "title": row.title,
            "entry": row.entry,
            "is_private": row.is_private,
            "can_edit": self.can_import and row.owner_id == self.request.user.pk,
            "updated_at": row.published_at or row.created_at,
            "warnings": row.warnings,
            "term_count": row.term_count,
            "path_count": row.path_count,
        }


class WikiApps(WikiBase):
    def get(self, request, slug):
        return Response([self.info(row) for row in self.visible().order_by("-published_at")])


class WikiImport(WikiBase):
    def post(self, request, slug):
        if not self.can_import:
            raise PermissionDenied
        data = PreviewInput(data=request.data)
        data.is_valid(raise_exception=True)
        upload = data.validated_data["file"]
        if upload.size > MAX_UPLOAD:
            raise ValidationError({"error": "应用包最大 16 MiB。"})
        app_id = data.validated_data.get("app_id")
        previous = get_object_or_404(self.visible(), app_id=app_id, owner=request.user) if app_id else None
        source = upload.read()
        try:
            package = parse_package(upload.name, source)
        except ValueError as exc:
            raise ValidationError({"error": str(exc)}) from exc
        html_gzip = gzip.compress(package["html"].encode(), compresslevel=3)
        with transaction.atomic():
            self.check_membership(request, lock=True)
            if not self.can_import:
                raise PermissionDenied
            return self.create_preview(request, previous, app_id, source, package, html_gzip)

    def create_preview(self, request, previous, app_id, source, package, html_gzip):
        # Superseded or abandoned previews are never published by the housekeeping pass.
        self.versions().filter(published_at=None, created_at__lt=timezone.now() - PREVIEW_TTL).delete(soft=False)
        terms = package["terms"]
        row = WikiApplicationVersion.objects.create(
            project=self.project,
            owner=request.user,
            app_id=app_id or uuid.uuid4(),
            based_on=previous.pk if previous else None,
            is_private=previous.is_private if previous else False,
            title=previous.title if previous else package["title"][:150],
            entry=package["entry"],
            source=source,
            html_gzip=html_gzip,
            warnings=package["warnings"],
            terms=terms,
            term_count=len(terms),
            path_count=sum(len(item["paths"]) for item in terms),
        )
        return Response(self.info(row), status=201)


class WikiPublish(WikiBase):
    @transaction.atomic
    def post(self, request, slug):
        data = PublishInput(data=request.data)
        data.is_valid(raise_exception=True)
        edit = data.validated_data
        self.check_membership(request, lock=True)
        row = self.preview(edit["version"], lock=True)
        old = self.versions().select_for_update().filter(app_id=row.app_id, current=True).first()
        if row.based_on != (old.pk if old else None):
            return Response({"error": "应用已更新，请重新上传并核对最新版本。"}, status=409)
        if old:
            if old.owner_id != request.user.pk or old.is_private != edit["is_private"]:
                raise PermissionDenied
            # Compare the bytes in PostgreSQL while both versions are locked.
            # The same source with a new title is still an intentional release.
            incoming = self.versions().filter(pk=row.pk).values("source")[:1]
            if old.title == edit["title"] and self.versions().filter(pk=old.pk, source=Subquery(incoming)).exists():
                self.versions().filter(pk=row.pk, published_at=None).delete(soft=False)
                return Response(self.info(old))
            self.versions().filter(pk=old.pk).update(current=False)
        row.title = edit["title"]
        row.is_private = edit["is_private"]
        row.current = True
        row.published_at = timezone.now()
        row.save(update_fields=["title", "is_private", "current", "published_at", "updated_at", "updated_by"])
        return Response(self.info(row))


class WikiContent(WikiBase):
    def get(self, request, slug, app_id=None, version=None):
        if not settings.WIKI_PREVIEW_ENABLED:
            return Response({"error": "交互预览已暂停，仍可搜索原文片段。"}, status=503)
        row = self.preview(version) if version else get_object_or_404(self.visible(), app_id=app_id)
        term = request.query_params.get("term")
        anchor = ""
        if term:
            hit = next((item for item in row.terms if item["id"] == term), None)
            if hit is None:
                return Response({"error": "最新版中找不到这个词条，请打开应用重新搜索。"}, status=404)
            anchor = hit["anchor"]
        html = gzip.decompress(row.html_gzip).decode()
        if not version and request.method == "GET" and request.query_params.get("track_visit", "true") == "true":
            # Share the existing per-user visit limit. Store a stable application ID, never its HTML or term.
            recent_visited_task(
                entity_name="wiki_app",
                entity_identifier=row.app_id,
                user_id=request.user.pk,
                project_id=self.project.pk,
                slug=slug,
            )
        return Response(
            {
                **self.info(row),
                "html": html,
                "anchor": anchor,
                "preview_origin": settings.WIKI_PREVIEW_ORIGIN,
            }
        )


class WikiHome(WikiBase):
    def assigned(self):
        user = self.request.user
        workspace = self.project.workspace_id
        assignments = IssueAssignee.objects.filter(
            workspace_id=workspace,
            assignee=user,
            project_id=F("issue__project_id"),
        )
        issues = ProjectSources(workspace, user).issues().filter(pk__in=assignments.values("issue_id"))
        rows = issues.order_by("-updated_at", "-pk").values(
            "id", "name", "sequence_id", "project__identifier", "project_id", "updated_at"
        )[:HOME_LIMIT]
        result = []
        for row in rows:
            key = f"{row['project__identifier']}-{row['sequence_id']}"
            result.append(
                {
                    "kind": "issue",
                    "id": str(row["id"]),
                    "project_id": str(row["project_id"]),
                    "title": f"{key} {row['name']}",
                    "issue_key": key,
                    "updated_at": row["updated_at"],
                }
            )
        return result

    def entries(self, *, recent):
        visits = {}
        pages = self.pages()
        apps = self.visible()
        if recent:
            # A visit records a pointer, never permission. Filter before limiting and again when loading titles.
            rows = (
                UserRecentVisit.objects.filter(
                    user=self.request.user,
                    project=self.project,
                    workspace_id=self.project.workspace_id,
                )
                .filter(
                    Q(entity_name="page", entity_identifier__in=pages.values("pk"))
                    | Q(entity_name="wiki_app", entity_identifier__in=apps.values("app_id"))
                )
                .values("entity_name", "entity_identifier")
                .annotate(latest=Max("visited_at"))
                .order_by("-latest", "entity_identifier")[:HOME_LIMIT]
            )
            visits = {(row["entity_name"], row["entity_identifier"]): row["latest"] for row in rows}
            pages = pages.filter(pk__in=[pk for kind, pk in visits if kind == "page"])
            apps = apps.filter(app_id__in=[pk for kind, pk in visits if kind == "wiki_app"])

        updates = []
        for kind, data in (
            ("page", pages.order_by("-updated_at", "pk").values_list("pk", "name", "updated_at")),
            ("wiki_app", apps.order_by("-published_at", "app_id").values_list("app_id", "title", "published_at")),
        ):
            for pk, title, updated in data[:HOME_LIMIT]:
                item = {
                    "kind": "page" if kind == "page" else "app",
                    "id": str(pk),
                    "project_id": str(self.project.pk),
                    "title": title or "未命名文档",
                    "updated_at": updated,
                }
                if recent:
                    item["visited_at"] = visits[kind, pk]
                updates.append(item)
        field = "visited_at" if recent else "updated_at"
        return sorted(updates, key=lambda row: row[field], reverse=True)[:HOME_LIMIT]

    def get(self, request, slug):
        return Response(
            {
                "assigned": self.assigned(),
                "recent": self.entries(recent=True),
                "updates": self.entries(recent=False),
            }
        )


class WikiAsk(WikiBase):
    def projects(self, args):
        if args["scope"] == "wiki":
            return None
        context_id = args.get("issue_id")
        projects = ProjectSources(self.project.workspace_id, self.request.user, args.get("project_id"), context_id)
        if context_id and not projects.issues().filter(pk=context_id).exists():
            raise NotFound
        return projects

    def sources(self, args):
        projects = self.projects(args)
        if projects is not None:
            yield from projects.cards(references=issue_references(args["question"]))
            yield from projects.reports()
        if args["scope"] == "project":
            return
        fields = ("id", "name", "description_html", "description_stripped", "updated_at")
        for page in self.pages().only(*fields).iterator(chunk_size=20):
            title = page.name or "未命名文档"
            yield {
                "kind": "page",
                "source_type": "page",
                "source_id": str(page.pk),
                "source_label": "Wiki 文档",
                "source_time": page.updated_at.isoformat(),
                "app_id": "",
                "project_id": str(self.project.id),
                "page_id": str(page.pk),
                "version": page.updated_at.isoformat(),
                "title": title,
                "terms": page_terms(page.description_html, page.description_stripped, title),
            }
        for row in self.visible().values("id", "app_id", "title", "terms", "published_at").iterator(chunk_size=1):
            yield {
                "kind": "app",
                "source_type": "app",
                "source_id": str(row["app_id"]),
                "source_label": "知识应用",
                "source_time": row["published_at"].isoformat(),
                "app_id": str(row["app_id"]),
                "project_id": str(self.project.id),
                "page_id": "",
                "version": str(row["id"]),
                "title": row["title"],
                "terms": row["terms"],
            }

    def still_visible(self, citation):
        if citation["kind"] == "app":
            return self.visible().filter(app_id=citation["app_id"], pk=citation["version"]).exists()
        if citation["kind"] == "page":
            return self.pages().filter(pk=citation["page_id"], updated_at=citation["version"]).exists()
        return citation["kind"] in ("issue", "report")

    def post(self, request, slug):
        data = QuestionInput(data=request.data)
        data.is_valid(raise_exception=True)
        args = data.validated_data

        def validate_citations(citations):
            self.check_permissions(request)
            projects = self.projects(args)
            if projects is not None and not projects.validate(citations):
                raise WikiConflict
            if not all(self.still_visible(item) for item in citations):
                raise WikiConflict

        result = answer_question(
            args["question"],
            self.sources(args),
            scope=args["scope"],
            generate=args["generate"] and settings.WIKI_ANSWERS_ENABLED,
            validate_citations=validate_citations,
        )
        # Recheck after generation, too. A slow model call can outlast a membership or release.
        validate_citations(result["citations"])
        if args["generate"] and not settings.WIKI_ANSWERS_ENABLED:
            result["status"] = "unavailable"
            result["answer"] = "AI 问答已暂停，已切换为全文搜索。"
        return Response(result)
