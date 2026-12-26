# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response

from plane.api.views.wiki_apps import WikiBase
from plane.bgtasks.wiki_review_task import refresh_wiki_review
from plane.db.models import Issue, ProjectMember, WikiReview
from plane.utils import wiki_maintenance as maintenance


class DestinationInput(serializers.Serializer):
    page_id = serializers.UUIDField(required=False)
    parent_id = serializers.UUIDField(required=False)
    app_id = serializers.UUIDField(required=False)
    term_id = serializers.CharField(max_length=128, required=False)
    use_ai = serializers.BooleanField(default=False)

    def validate(self, data):
        if sum(key in data for key in ("page_id", "parent_id", "app_id")) > 1:
            raise ValidationError("只能选择一个目标。")
        if ("app_id" in data) != ("term_id" in data):
            raise ValidationError("请选择应用和词条。")
        return data


class CandidateInput(DestinationInput):
    issue_id = serializers.UUIDField()


class ReviewInput(DestinationInput):
    action = serializers.ChoiceField(choices=("edit", "approve", "reject", "retry"))
    expected_updated_at = serializers.DateTimeField()
    proposal = serializers.CharField(required=False, max_length=8000)
    note = serializers.CharField(required=False, max_length=2000, allow_blank=True)
    confirm_audience = serializers.BooleanField(default=False)


class ReviewBase(WikiBase):
    def check_permissions(self, request):
        super().check_permissions(request)
        if not self.can_import or not maintenance.members(self.project).filter(member=request.user).exists():
            raise PermissionDenied
        if request.method == "POST" and not maintenance.enabled():
            raise PermissionDenied("文档维护已暂停。")

    def cards(self):
        projects = ProjectMember.objects.filter(
            workspace_id=self.project.workspace_id,
            project__workspace_id=self.project.workspace_id,
            project__deleted_at=None,
            project__archived_at=None,
            member=self.request.user,
            is_active=True,
            role__gte=15,
        )
        return Issue.issue_objects.filter(
            workspace_id=self.project.workspace_id, project_id__in=projects.values("project_id")
        )

    def reviews(self):
        return WikiReview.objects.filter(project=self.project, issue_id__in=self.cards().values("id")).select_related(
            "issue__state", "issue__project", "project"
        )

    def resolve(self, review, *, lock=False):
        item = maintenance.target(review, lock=lock)
        if (review.target_private or maintenance.private(item)) and maintenance.owner_id(item) != self.request.user.pk:
            raise NotFound
        assigned = maintenance.owner(review, item)
        if (
            assigned != self.request.user
            and self.membership.role != 20
            and review.created_by_id != self.request.user.pk
        ):
            raise NotFound
        return item, assigned

    def info(self, review):
        item, assigned = self.resolve(review)
        state = review.status
        evidence_current = maintenance.current(review.issue, review)
        if not evidence_current:
            state = "recheck"
        elif state in ("pending", "unassigned"):
            state = "pending" if assigned else "unassigned"
        indexed = "pending"
        if review.published_page_id:
            page = maintenance.pages(self.project).filter(pk=review.published_page_id).first()
            if not page or (maintenance.private(page) and page.owned_by_id != self.request.user.pk):
                raise NotFound
            indexed = "ready" if page.updated_at.isoformat() == review.published_version else "superseded"
        elif review.kind == "html":
            indexed = "unchanged"
        if review.history and review.history[-1]["action"] == "index_failed":
            indexed = "failed"
        audience, allowed = maintenance.audience(review, item)
        return {
            "id": review.pk,
            "kind": review.kind,
            "status": state,
            "issue_id": review.issue_id,
            "issue_title": review.issue.name,
            "identifier": f"{review.issue.project.identifier}-{review.issue.sequence_id}",
            "source_project_id": review.issue.project_id,
            "source_text": review.source_text if evidence_current else "",
            "source_comment_id": review.source_comment_id if evidence_current else None,
            "target_project_id": self.project.pk,
            "target_id": review.target_id,
            "target_title": review.target_title,
            "term_id": review.term_id,
            "owner_id": assigned.pk if assigned else None,
            "owner_name": assigned.display_name if assigned else "",
            "before": review.before,
            "proposal": review.proposal if evidence_current else "",
            "note": review.note,
            "updated_at": review.updated_at,
            "reviewer_id": review.reviewer_id,
            "published_version": review.published_version,
            "published_page_id": review.published_page_id,
            "index_status": indexed,
            "history": review.history,
            "can_review": maintenance.enabled()
            and assigned == self.request.user
            and state not in ("published", "rejected", "acknowledged"),
            "audience": "仅通知维护者，不修改应用。" if review.kind == "html" else audience,
            "audience_allowed": allowed or review.kind == "html",
        }

    def refreshed(self, row):
        self.check_permissions(self.request)
        return self.info(get_object_or_404(self.reviews(), pk=row.pk))


class WikiReviews(ReviewBase):
    def get(self, request, slug):
        results = []
        for review in self.reviews():
            try:
                results.append(self.info(review))
            except NotFound:
                continue
        return Response({"enabled": maintenance.enabled(), "can_scan": self.membership.role == 20, "results": results})

    def post(self, request, slug):
        data = CandidateInput(data=request.data)
        data.is_valid(raise_exception=True)
        destination = dict(data.validated_data)
        use_ai = destination.pop("use_ai")
        issue = get_object_or_404(self.cards(), pk=destination.pop("issue_id"))
        row = maintenance.enqueue(self.project, issue.pk, actor=request.user, destination=destination)
        if row is None:
            return Response({"error": "仅已完成的交付可生成维护建议。"}, status=409)
        created = getattr(row, "new_candidate", False)
        if use_ai and created:
            row = maintenance.generate(row, request.user)
        return Response(self.refreshed(row), status=201 if created else 200)


class WikiReviewScan(ReviewBase):
    def post(self, request, slug):
        if self.membership.role != 20:
            raise PermissionDenied
        cards = self.cards().filter(Q(state__group="completed") | Q(wiki_reviews__project=self.project))
        processed = 0
        for issue_id in cards.values_list("id", flat=True).iterator(chunk_size=100):
            refresh_wiki_review.delay(str(self.project.workspace_id), str(issue_id))
            processed += 1
        return Response({"processed": processed})


class WikiReviewAction(ReviewBase):
    def post(self, request, slug, pk):
        data = ReviewInput(data=request.data)
        data.is_valid(raise_exception=True)
        args = data.validated_data
        with transaction.atomic():
            self.check_membership(request, lock=True)
            issue_id = get_object_or_404(self.reviews().only("issue_id").select_related(None), pk=pk).issue_id
            issue = get_object_or_404(self.cards().select_for_update(of=("self",)), pk=issue_id)
            get_object_or_404(maintenance.members(issue.project).select_for_update(of=("self",)), member=request.user)
            row = get_object_or_404(self.reviews().select_for_update(of=("self",)), pk=pk)
            item, assigned = self.resolve(row, lock=True)
            if assigned != request.user:
                raise PermissionDenied
            if row.updated_at != args["expected_updated_at"]:
                return Response({"error": "审核记录已更新，请刷新后重试。"}, status=409)
            action = args["action"]
            if row.status in ("published", "rejected", "acknowledged") and maintenance.current(issue, row):
                return Response({"error": "此建议已处理。"}, status=409)
            if action == "retry":
                if not issue.state or issue.state.group != "completed":
                    return Response({"error": "卡片未完成，暂时不能重新生成。"}, status=409)
                if any(args.get(key) for key in ("app_id", "page_id", "parent_id")):
                    if row.published_version or row.target_private != maintenance.private(item):
                        return Response({"error": "已发布或权限变化的审核记录不能改换目标。"}, status=409)
                    try:
                        item = maintenance.set_destination(row, args, request.user)
                    except maintenance.ReviewConflict as exc:
                        return Response({"error": str(exc)}, status=409)
                    if maintenance.owner(row, item) != request.user:
                        raise PermissionDenied
                elif row.kind == "draft" and row.published_page_id:
                    row.kind, row.target_id = "update", row.published_page_id
                    item, assigned = self.resolve(row, lock=True)
                    if assigned != request.user:
                        raise PermissionDenied
                maintenance.prepare(row, item, request.user)
            elif action == "reject":
                if not maintenance.current(issue, row, lock=True):
                    # Keep the rejected delivery's fingerprint in history, but
                    # never redisplay removed evidence or stale generated text.
                    row.source_comment_id, row.source_text, row.source_hash = maintenance.delivery(issue, lock=True)
                    row.proposal = ""
                row.status = "rejected"
                row.reviewer = request.user
                row.note = args.get("note", "")
                maintenance.record(row, row.status, request.user, row.note)
            else:
                if not maintenance.current(issue, row, lock=True):
                    maintenance.mark_recheck(row, "原卡片已重开或交付依据已变化。")
                    return Response({"error": row.note}, status=409)
                if row.status not in ("pending", "unassigned"):
                    return Response({"error": "请先重新生成并比对建议。"}, status=409)
                if action == "edit":
                    if not args.get("proposal"):
                        raise ValidationError("请提交修改后的建议。")
                    row.proposal = args["proposal"]
                    row.note = args.get("note", "")
                    maintenance.record(row, "edited", request.user, row.note)
                else:
                    if not args["confirm_audience"]:
                        raise ValidationError("请核对并确认目标读者范围。")
                    try:
                        with transaction.atomic():
                            if row.kind != "html" and args.get("proposal") and row.proposal != args["proposal"]:
                                row.proposal = args["proposal"]
                                maintenance.record(row, "edited", request.user)
                            maintenance.publish(row, item, request.user)
                    except maintenance.ReviewConflict as exc:
                        row.refresh_from_db()
                        if isinstance(exc, maintenance.IndexFailure):
                            row.status = "failed"
                            row.note = str(exc)
                            maintenance.record(row, "index_failed", request.user, row.note)
                        else:
                            maintenance.mark_recheck(row, str(exc))
                        return Response({"error": str(exc)}, status=409)
                    row.reviewer = request.user
                    row.note = args.get("note", "")
                    maintenance.record(row, row.status, request.user, row.note, version=row.published_version)
        if action == "retry" and args["use_ai"]:
            row = maintenance.generate(row, request.user)
        return Response(self.refreshed(row))
