# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Shared closing rules for the web app and token-authenticated work item API."""

from html import escape

from django.db import transaction
from rest_framework import serializers

from plane.db.models import FileAsset, Issue, IssueComment, StateGroup


CLOSED_GROUPS = (StateGroup.COMPLETED, StateGroup.CANCELLED)
RESULT_SOURCE = "plane-closure"


def validate_state_group(state, group):
    # Moving a populated state into a closed group would close all its cards
    # without going through the work item serializers.
    if state and group in CLOSED_GROUPS and state.group != group and Issue.objects.filter(state=state).exists():
        raise serializers.ValidationError({"group": "请先逐张填写关单结果并移出该状态下的卡片。"})


class IssueResultMixin(serializers.Serializer):
    result_text = serializers.CharField(
        required=False,
        write_only=True,
        allow_blank=True,
        allow_null=True,
        max_length=4000,
        help_text="关单结果说明，和结果附件至少提供一项。",
    )
    result_attachment_id = serializers.UUIDField(
        required=False, write_only=True, allow_null=True, help_text="本卡片已上传的结果附件 ID。"
    )

    def validate(self, attrs):
        text = attrs.pop("result_text", "") or ""
        attachment_id = attrs.pop("result_attachment_id", None)
        if self.initial_data.get("result_text") is not None and not isinstance(self.initial_data["result_text"], str):
            raise serializers.ValidationError({"result_text": "请填写文字说明。"})
        if not any(char.isprintable() and not char.isspace() for char in text):
            text = ""

        # A null state (or creating a card without one) resolves to the project's
        # default, which may itself be a closed state.
        previous = self.instance.state_id if self.instance else None
        if not attrs.get("state") and ("state" in attrs or previous is None):
            attrs["state"] = Issue.default_state_for(self.context["project_id"])
        state = attrs.get("state")
        self.closing = bool(state and state.pk != previous and state.group in CLOSED_GROUPS)
        if (text or attachment_id) and (not state or state.group not in CLOSED_GROUPS):
            raise serializers.ValidationError({"result_text": "仅在完成或取消卡片时填写结果。"})
        if self.closing and state.group == "completed" and self.instance:
            run = getattr(self.instance, "card_run", None)
            if run and run.actual < run.target:
                raise serializers.ValidationError({"result_text": "请在「周期任务」中登记达到目标的实际完成量。"})
        if self.closing and not text and not attachment_id:
            raise serializers.ValidationError({"result_text": "关闭卡片时请填写结果说明或选择结果附件。"})
        if self.closing and attachment_id and not self.instance:
            raise serializers.ValidationError({"result_attachment_id": "新建卡片时请填写文字说明。"})
        self.result_text = text
        self.result_attachment_id = attachment_id
        return attrs

    @transaction.atomic
    def save(self, **kwargs):
        # ModelSerializer writes all fields. Don't let a concurrent stale PATCH
        # silently restore an old closed state after the card was reopened.
        if (
            self.instance
            and not Issue.objects.select_for_update()
            .filter(pk=self.instance.pk, state_id=self.instance.state_id)
            .exists()
        ):
            raise serializers.ValidationError({"state": "卡片状态已变化，请刷新后重试。"})

        if not self.closing:
            return super().save(**kwargs)

        lines = ["<p>【关单结果】</p>"]
        if self.result_text:
            lines.append("<p>" + escape(self.result_text).replace("\n", "<br>") + "</p>")
        if self.result_attachment_id:
            attachment = (
                FileAsset.objects.select_for_update()
                .filter(
                    pk=self.result_attachment_id,
                    issue=self.instance,
                    workspace_id=self.instance.workspace_id,
                    project_id=self.instance.project_id,
                    entity_type=FileAsset.EntityTypeContext.ISSUE_ATTACHMENT,
                    is_uploaded=True,
                    is_deleted=False,
                    is_archived=False,
                )
                .first()
            )
            if not attachment or not attachment.asset:
                raise serializers.ValidationError({"result_attachment_id": "请选择本卡片已上传且可用的附件。"})
            name = str(attachment.attributes.get("name") or attachment.pk)
            lines.append(f'<p>结果附件：<a href="{escape(attachment.asset_url)}">{escape(name)}</a></p>')

        creating = self.instance is None
        issue = super().save(**kwargs)
        IssueComment.objects.create(
            issue=issue,
            project=issue.project,
            workspace_id=issue.workspace_id,
            actor_id=issue.created_by_id if creating else issue.updated_by_id,
            comment_html="".join(lines),
            external_source=RESULT_SOURCE,
        )
        return issue
