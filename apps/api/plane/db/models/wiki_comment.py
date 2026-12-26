# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db import models

from .base import BaseModel


class WikiComment(BaseModel):
    """A discussion anchored in the document and governed by its current permissions."""

    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="wiki_comments")
    page = models.ForeignKey("db.Page", on_delete=models.CASCADE, related_name="wiki_comments")
    author = models.ForeignKey("db.User", on_delete=models.CASCADE, related_name="wiki_comments")
    anchor = models.CharField(max_length=64)
    block_id = models.UUIDField(null=True)
    body = models.TextField()

    class Meta:
        db_table = "wiki_comments"
        ordering = ("created_at", "id")
        indexes = [models.Index(fields=["page", "project", "created_at"])]
