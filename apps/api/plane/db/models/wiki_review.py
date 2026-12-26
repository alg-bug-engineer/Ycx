# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db import models

from .base import BaseModel


class WikiReview(BaseModel):
    """One review thread per delivered card, including subsequent reopenings."""

    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="wiki_reviews")
    issue = models.ForeignKey("db.Issue", on_delete=models.CASCADE, related_name="wiki_reviews")
    kind = models.CharField(max_length=12)
    status = models.CharField(max_length=16)
    source_comment_id = models.UUIDField(null=True)
    source_hash = models.CharField(max_length=64)
    source_text = models.TextField(blank=True)
    # A page, parent directory or stable application ID. Never fall back to
    # another target when this ID can no longer be resolved.
    target_id = models.UUIDField(null=True)
    target_title = models.TextField()
    target_private = models.BooleanField(default=False)
    target_hash = models.CharField(max_length=64)
    term_id = models.CharField(max_length=128, blank=True)
    before = models.TextField(blank=True)
    proposal = models.TextField(blank=True)
    note = models.TextField(blank=True)
    reviewer = models.ForeignKey("db.User", on_delete=models.SET_NULL, null=True, related_name="reviewed_wiki_changes")
    published_page_id = models.UUIDField(null=True)
    published_version = models.CharField(max_length=64, blank=True)
    history = models.JSONField(default=list)

    class Meta:
        db_table = "wiki_reviews"
        ordering = ("-updated_at", "pk")
        constraints = [
            models.UniqueConstraint(fields=["project", "issue"], name="wiki_review_delivery_unique"),
        ]
