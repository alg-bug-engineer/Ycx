# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Read live project evidence with the same access constraints as its original views."""

from hashlib import sha256

from django.db.models import F, Prefetch, Q

from plane.app.permissions import ROLE
from plane.db.models import EmailNotificationLog, Issue, IssueActivity, IssueAssignee, IssueComment
from plane.db.models import ProjectMember, WorkspaceMember
from plane.db.models.issue import DeliveryEntry
from plane.utils.daily_report import REPORT_TYPES, STATE_NAMES
from plane.utils.issue_result import RESULT_SOURCE


_ACTIVITY = {
    "state": "状态",
    "priority": "优先级",
    "target_date": "截止日期",
    "start_date": "开始日期",
    "assignees": "负责人",
    "name": "标题",
}
_GROUPS = {
    "completed": "已完成",
    "cancelled": "已取消",
    "started": "进行中",
    "unstarted": "未开始",
    "backlog": "待规划",
}


def _card_sources(issue, context_id):
    key = f"{issue.project.identifier}-{issue.sequence_id}"
    group = issue.state.group if issue.state else ""
    state = _GROUPS.get(group, "未设置")
    if issue.state and issue.state.name != state:
        state += f"（{issue.state.name}）"
    title = f"{key} {issue.name}"
    base = {
        "kind": "issue",
        "project_id": str(issue.project_id),
        "app_id": "",
        "page_id": str(issue.pk),
        "issue_key": key,
        "issue_name": issue.name,
        "title": title,
        "context_issue": issue.pk == context_id,
        "state_group": group,
    }

    def evidence(kind, label, row, text, at):
        # Also invalidate references on queryset updates that bypass auto_now,
        # e.g. a status change, deleted assignee or revised periodic run count.
        revision = (
            title,
            issue.project.name,
            state,
            issue.updated_at.isoformat(),
            row.updated_at.isoformat(),
            label,
            text,
        )
        return {
            **base,
            "source_type": kind,
            "source_id": str(row.pk),
            "source_label": label,
            "source_time": at.isoformat(),
            "version": sha256(repr(revision).encode()).hexdigest(),
            "terms": [
                {
                    "id": f"{kind}:{row.pk}",
                    "title": issue.name if kind == "issue" else label,
                    "paths": [f"{issue.project.name} / {label}"],
                    "aliases": [key],
                    "text": text,
                    "anchor": "",
                }
            ],
        }

    yield evidence("issue", "工作项要求", issue, issue.description_stripped or issue.name, issue.updated_at)
    progress = [f"{key} 当前状态为{state}。"]
    if group == "completed" and issue.completed_at:
        progress.append(f"完成时间为 {issue.completed_at.isoformat()}。")
    if issue.owners:
        progress.append(f"负责人为{'、'.join(a.assignee.display_name for a in issue.owners)}。")
    if issue.start_date:
        progress.append(f"开始日期为 {issue.start_date}。")
    if issue.target_date:
        progress.append(f"截止日期为 {issue.target_date}。")
    run = getattr(issue, "card_run", None)
    if run:
        progress.append(f"周期任务实际完成量为 {run.actual}/{run.target}。")
    yield evidence("progress", "当前进度", issue, "".join(progress), issue.updated_at)

    has_closure = False
    for comment in issue.notes:
        if not comment.comment_stripped.strip():
            continue
        kind, label = "comment", "评论"
        if comment.external_source == RESULT_SOURCE:
            kind = "delivery"
            if has_closure or group not in ("completed", "cancelled"):
                label = "历史关单记录"
            elif group == "cancelled":
                label = "取消说明"
            elif issue.completed_at and comment.created_at < issue.completed_at:
                label = "历史关单记录"
            else:
                label = "交付结果"
            has_closure = True
        yield evidence(kind, label, comment, comment.comment_stripped, comment.edited_at or comment.created_at)
    for event in issue.changes:
        old, new = event.old_value or "未设置", event.new_value or "未设置"
        if event.field == "state":
            old, new = STATE_NAMES.get(old, old), STATE_NAMES.get(new, new)
        label = _ACTIVITY[event.field] + "变更"
        yield evidence("activity", label, event, f"{label}，从{old}改为{new}。", event.created_at)
    for entry in issue.entries:
        label = {"estimate": "预计工时", "actual": "实际工时", "reason": "延期原因"}[entry.kind]
        text = entry.note if entry.kind == "reason" else f"{entry.minutes} 分钟"
        yield evidence("progress", label, entry, f"{entry.day} {label}为{text}。", entry.updated_at)


class ProjectSources:
    """A short-lived permission snapshot. Construct a fresh instance for each validation."""

    def __init__(self, workspace_id, user, project_id=None, context_id=None):
        self.workspace_id = workspace_id
        self.user = user
        self.context_id = context_id
        self.memberships = ProjectMember.objects.filter(
            member=user,
            workspace_id=workspace_id,
            project__workspace_id=workspace_id,
            project__deleted_at=None,
            project__archived_at=None,
            is_active=True,
            role__gte=ROLE.GUEST.value,
        )
        if project_id is not None:
            self.memberships = self.memberships.filter(project_id=project_id)
        # Delivery entries and daily reports require non-guest roles at both levels.
        allowed = WorkspaceMember.objects.filter(
            workspace_id=workspace_id, member=user, is_active=True, role__gte=ROLE.MEMBER.value
        ).exists()
        self.full = self.memberships.filter(role__gte=ROLE.MEMBER.value) if allowed else self.memberships.none()

    def issues(self):
        return Issue.issue_objects.filter(
            workspace_id=self.workspace_id,
            project_id__in=self.memberships.values("project_id"),
        ).filter(
            Q(created_by_id=self.user.pk)
            | Q(project__guest_view_all_features=True)
            | Q(project_id__in=self.full.values("project_id"))
        )

    def cards(self, ids=None, *, references=()):
        issues = self.issues()
        if ids is not None:
            issues = issues.filter(pk__in=ids)
        elif references:
            selected = Q(pk=self.context_id)
            for identifier, number in references:
                selected |= Q(project__identifier__iexact=identifier, sequence_id=number)
            issues = issues.filter(selected)
        linked = {"workspace_id": self.workspace_id, "project_id": F("issue__project_id")}
        comments = (
            IssueComment.objects.filter(**linked)
            .only(
                "issue_id",
                "external_source",
                "comment_stripped",
                "created_at",
                "edited_at",
                "updated_at",
            )
            .order_by("-created_at", "-pk")
        )
        events = (
            IssueActivity.objects.filter(**linked, field__in=_ACTIVITY)
            .only(
                "issue_id",
                "field",
                "old_value",
                "new_value",
                "created_at",
                "updated_at",
            )
            .order_by("-created_at", "-pk")
        )
        entries = (
            DeliveryEntry.objects.filter(
                issue__project_id__in=self.full.values("project_id"),
                kind__in=("reason", "actual", "estimate"),
            )
            .exclude(issue__state__group="cancelled")
            .filter(~Q(kind="reason") | Q(activity__issue_id=F("issue_id"), activity__deleted_at=None))
            .order_by("-updated_at")
        )
        owners = (
            IssueAssignee.objects.filter(**linked).select_related("assignee").only("issue_id", "assignee__display_name")
        )
        issues = (
            issues.select_related("project", "state", "card_run")
            .only(
                "name",
                "sequence_id",
                "description_stripped",
                "updated_at",
                "completed_at",
                "start_date",
                "target_date",
                "project__name",
                "project__identifier",
                "state__name",
                "state__group",
                "card_run",
            )
            .prefetch_related(
                Prefetch("issue_comments", queryset=comments, to_attr="notes"),
                Prefetch("issue_activity", queryset=events, to_attr="changes"),
                Prefetch("deliveryentry_set", queryset=entries, to_attr="entries"),
                Prefetch("issue_assignee", queryset=owners, to_attr="owners"),
            )
        )
        for issue in issues.order_by("-updated_at", "-pk").iterator(chunk_size=100):
            yield from _card_sources(issue, self.context_id)

    def reports(self, ids=None):
        # Legacy dispatch rows only contain a date, time and delivery status.
        # A mail receipt is not a historical snapshot. Never rebuild one from today's cards.
        rows = EmailNotificationLog.objects.filter(
            entity="daily_report",
            entity_name__in=REPORT_TYPES,
            entity_identifier__in=self.full.values("project_id"),
            receiver=self.user,
            sent_at__isnull=False,
            data__status__in=("sent", "fallback"),
            data__has_key="report_text",
        )
        if ids is not None:
            rows = rows.filter(pk__in=ids)
        for row in rows.order_by("-sent_at").iterator(chunk_size=50):
            text = row.data.get("report_text")
            if not isinstance(text, str) or not text.strip():
                continue
            label = REPORT_TYPES[row.entity_name]
            title = f"{row.data.get('day', '')} {label}".strip()
            yield {
                "kind": "report",
                "source_type": "report",
                "source_id": str(row.pk),
                "source_label": label,
                "source_time": row.sent_at.isoformat(),
                "project_id": str(row.entity_identifier),
                "page_id": "",
                "app_id": "",
                "title": title,
                "version": sha256((title + text).encode()).hexdigest(),
                "terms": [{"id": str(row.pk), "title": title, "paths": [], "aliases": [], "text": text, "anchor": ""}],
            }

    def validate(self, citations):
        issues = {c["page_id"] for c in citations if c["kind"] == "issue"}
        reports = {c["source_id"] for c in citations if c["kind"] == "report"}
        if not issues and not reports:
            return True

        def key(row):
            return tuple(
                row[field] for field in ("source_type", "project_id", "page_id", "source_id", "source_time", "version")
            )

        expected = {key(c) for c in citations if c["kind"] in ("issue", "report")}
        expected.difference_update(key(row) for row in self.cards(issues))
        expected.difference_update(key(row) for row in self.reports(reports))
        return not expected
