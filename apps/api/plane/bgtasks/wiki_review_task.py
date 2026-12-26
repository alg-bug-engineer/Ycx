# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from celery import shared_task
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from plane.db.models import Issue, IssueComment
from plane.utils.issue_result import RESULT_SOURCE
from plane.utils.wiki_maintenance import enabled, observe_delivery


@shared_task
def refresh_wiki_review(workspace_id, issue_id):
    observe_delivery(workspace_id, issue_id)


@receiver(post_save, sender=Issue)
@receiver(post_save, sender=IssueComment)
def on_delivery_change(sender, instance, created, raw, **kwargs):
    if raw or not enabled():
        return
    if sender is IssueComment:
        if instance.external_source != RESULT_SOURCE or kwargs.get("update_fields") == frozenset({"description_id"}):
            return
        issue_id = instance.issue_id
    else:
        if not created and "state_id" not in getattr(instance, "_changes_on_save", ()):
            return
        if created and not instance.completed_at:
            return
        issue_id = instance.pk
    # Closing an issue writes both its state and result inside one transaction.
    # The worker must only see committed evidence. Duplicate deliveries are safe.
    transaction.on_commit(
        lambda: refresh_wiki_review.delay(str(instance.workspace_id), str(issue_id)),
        robust=True,
    )
