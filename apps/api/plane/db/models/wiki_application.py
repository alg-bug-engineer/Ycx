# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import uuid

from django.db import models

from .base import BaseModel


class WikiApplicationVersion(BaseModel):
    """A preview becomes an immutable release. Keep its document and search data together."""

    project = models.ForeignKey("db.Project", on_delete=models.CASCADE, related_name="wiki_versions")
    owner = models.ForeignKey("db.User", on_delete=models.CASCADE, related_name="wiki_versions")
    app_id = models.UUIDField(default=uuid.uuid4, db_index=True)
    based_on = models.UUIDField(null=True)
    is_private = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, db_index=True)
    current = models.BooleanField(default=False)
    title = models.CharField(max_length=150)
    entry = models.TextField()
    warnings = models.JSONField(default=list)
    term_count = models.PositiveIntegerField()
    path_count = models.PositiveIntegerField()
    terms = models.JSONField(default=list)
    # Never serve these as same-origin executable attachments.
    html_gzip = models.BinaryField()
    source = models.BinaryField()

    class Meta:
        db_table = "wiki_application_versions"
        constraints = [
            models.UniqueConstraint(
                fields=["app_id"], condition=models.Q(current=True), name="wiki_app_one_current_release"
            ),
            models.CheckConstraint(
                condition=models.Q(current=False) | models.Q(published_at__isnull=False),
                name="wiki_app_current_is_published",
            ),
        ]
