# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Offline Wiki inventory and immutable release maintenance. Do not execute imported HTML."""

import gzip
import io
import json
import re
import zlib
from contextlib import closing
from hashlib import sha256
from uuid import UUID
from zipfile import is_zipfile

from botocore.exceptions import BotoCoreError, ClientError
from django.core.management.base import CommandError
from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.utils import timezone

from plane.app.permissions import ROLE
from plane.db.models import (
    FileAsset,
    IssueComment,
    Page,
    PageVersion,
    Project,
    ProjectMember,
    ProjectPage,
    WikiApplicationVersion,
    WikiComment,
    WikiReview,
    WorkspaceMember,
)
from plane.settings.storage import S3Storage
from plane.utils.issue_result import RESULT_SOURCE
from plane.utils.wiki_package import MAX_EXPANDED, parse_package


def _groups(rows, field):
    return {str(key): total for key, total in rows.order_by().values_list(field).annotate(total=Count("pk"))}


def _cycle_count(parents):
    """Check the parent graph in linear time, including malformed self-links."""
    done = set()
    cycles = 0
    for start in parents:
        path = set()
        node = start
        while node in parents and node not in done:
            if node in path:
                cycles += 1
                break
            path.add(node)
            node = parents[node]
        done.update(path)
    return cycles


def inventory(project):
    """Only report counts. Do not dump document names, discussions, emails or storage keys."""
    workspace_id = project.workspace_id
    links = ProjectPage.objects.filter(project=project)
    pages = Page.objects.filter(workspace_id=workspace_id, pk__in=links.values("page_id"))
    page_ids = pages.values("pk")
    parents = dict(pages.values_list("pk", "parent_id"))
    files = FileAsset.objects.filter(
        project=project,
        entity_type__in=("WIKI_FILE", "PAGE_DESCRIPTION"),
        is_deleted=False,
    )
    comments = WikiComment.objects.filter(project=project)
    reviews = WikiReview.objects.filter(project=project)
    versions = WikiApplicationVersion.objects.filter(project=project)
    published = versions.filter(published_at__isnull=False)
    current = published.filter(current=True)
    workspace_users = WorkspaceMember.objects.filter(workspace_id=workspace_id, is_active=True, member__is_active=True)
    members = ProjectMember.objects.filter(project=project, is_active=True)
    valid_members = members.filter(workspace_id=workspace_id, member_id__in=workspace_users.values("member_id"))
    invalid_links = links.exclude(workspace_id=workspace_id, page_id__in=page_ids)
    active_attachments = files.filter(is_uploaded=True, is_archived=False)
    source_issue_gone = reviews.exclude(
        issue__workspace_id=workspace_id,
        issue__deleted_at=None,
        issue__project__deleted_at=None,
    )
    original_comment = IssueComment.objects.filter(
        workspace_id=workspace_id,
        pk=OuterRef("source_comment_id"),
        issue_id=OuterRef("issue_id"),
        project_id=OuterRef("issue__project_id"),
        external_source=RESULT_SOURCE,
    )
    missing_page = ~Q(target_id__in=page_ids)
    missing_app = ~Q(target_id__in=current.values("app_id"))
    bad_targets = reviews.filter(
        (Q(kind="html") & missing_app)
        | (Q(kind="update") & missing_page)
        | (Q(kind="draft", target_id__isnull=False) & missing_page)
        | (Q(status="published") & ~Q(published_page_id__in=page_ids))
    )
    releases = {
        (app, version): (app, base) if base else None
        for app, version, base in published.values_list("app_id", "pk", "based_on")
    }
    problems = {
        "invalid_page_links": invalid_links.count(),
        "missing_parents": sum(parent is not None and parent not in parents for parent in parents.values()),
        "parent_cycles": _cycle_count(parents),
        "invalid_access": pages.exclude(access__in=(Page.PUBLIC_ACCESS, Page.PRIVATE_ACCESS)).count(),
        "invalid_attachments": active_attachments.exclude(workspace_id=workspace_id, page_id__in=page_ids).count(),
        "missing_file_keys": active_attachments.filter(asset="").count(),
        "orphan_comments": comments.exclude(page_id__in=page_ids).count(),
        "missing_review_issues": source_issue_gone.count(),
        "missing_review_comments": reviews.exclude(source_comment_id=None).filter(~Exists(original_comment)).count(),
        "missing_review_targets": bad_targets.count(),
        "invalid_memberships": members.count() - valid_members.count(),
        "guest_role_conflicts": valid_members.filter(
            role__gt=ROLE.GUEST.value,
            member_id__in=workspace_users.filter(role=ROLE.GUEST.value).values("member_id"),
        ).count(),
        "missing_current": published.values("app_id").order_by().distinct().count() - current.count(),
        "invalid_version_bases": sum(base is not None and base not in releases for base in releases.values()),
        "version_cycles": _cycle_count(releases),
        "conflicting_owners_or_privacy": published.order_by()
        .values("app_id")
        .annotate(
            owners=Count("owner_id", distinct=True),
            scopes=Count("is_private", distinct=True),
        )
        .filter(Q(owners__gt=1) | Q(scopes__gt=1))
        .count(),
    }
    return {
        "project": str(project.pk),
        "workspace_projects": Project.objects.filter(workspace_id=workspace_id).count(),
        "workspace_project_documents": ProjectPage.objects.filter(
            workspace_id=workspace_id,
            page__workspace_id=workspace_id,
            page__deleted_at=None,
            project__workspace_id=workspace_id,
            project__deleted_at=None,
        )
        .values("page_id")
        .order_by()
        .distinct()
        .count(),
        "documents": len(parents),
        "archived": pages.filter(archived_at__isnull=False).count(),
        "locked": pages.filter(is_locked=True).count(),
        "private_documents": pages.filter(access=Page.PRIVATE_ACCESS).count(),
        "document_versions": PageVersion.objects.filter(page_id__in=page_ids, workspace_id=workspace_id).count(),
        "attachments": _groups(files, "entity_type"),
        "active_attachments": active_attachments.count(),
        "comments": comments.count(),
        "reviews": _groups(reviews, "status"),
        "workspace_roles": _groups(workspace_users, "role"),
        "project_roles": _groups(valid_members, "role"),
        "guest_view_all_features": project.guest_view_all_features,
        "page_view": project.page_view,
        "applications": current.count(),
        "private_applications": current.filter(is_private=True).count(),
        "releases": len(releases),
        "drafts": versions.filter(published_at=None).count(),
        "problems": {key: count for key, count in problems.items() if count},
    }


def _storage_baseline(project, filename):
    """Accept complete successful storage checks from this workspace and project only."""
    entries = {}
    summary = None
    try:
        with open(filename, encoding="utf-8") as stream:
            for line in stream:
                item = json.loads(line)
                if item["workspace"] != project.workspace.slug:
                    raise ValueError
                if item["event"] == "inventory" and item["problems"]:
                    raise ValueError
                if item["event"] == "summary" and item["differences"]:
                    raise ValueError
                if item["event"] == "storage_summary":
                    if summary is not None or item["project"] != str(project.pk) or item["failures"] != 0:
                        raise ValueError
                    summary = item
                elif item["event"] == "attachment":
                    pk = UUID(item["id"])
                    if (
                        pk in entries
                        or summary is not None
                        or item["status"] not in ("readable", "matched")
                        or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
                    ):
                        raise ValueError
                    entries[pk] = (UUID(item["page"]), item["sha256"])
        if summary is None or summary["checked"] != len(entries):
            raise ValueError
    except (OSError, ValueError, KeyError, AttributeError, TypeError, RecursionError):
        raise CommandError("附件基线无效、不完整或不属于当前工作区及 Wiki。") from None
    return entries


def _read_attachment(storage, row):
    """GET only. Do not log server messages, object paths, file names, or file contents."""
    try:
        obj = storage.s3_client.get_object(Bucket=storage.aws_storage_bucket_name, Key=row["asset"])
        digest = sha256()
        count = 0
        with closing(obj["Body"]) as body:
            for chunk in body.iter_chunks(256 * 1024):
                count += len(chunk)
                digest.update(chunk)
        metadata = row["storage_metadata"] or {}
        # Presigned editor uploads store an upper limit. WikiFiles records the exact length.
        if not isinstance(metadata, dict):
            return {"status": "invalid_metadata"}
        expected = row["size"] if row["entity_type"] == "WIKI_FILE" else metadata.get("ContentLength")
        if (
            count != obj["ContentLength"]
            or (expected is not None and expected != count)
            or (expected is None and row["size"] > 0 and row["size"] < count)
        ):
            return {"status": "size_mismatch", "bytes": count}
        return {"status": "readable", "bytes": count, "sha256": digest.hexdigest()}
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code in ("NoSuchKey", "404", "NotFound"):
            return {"status": "missing"}
    except (BotoCoreError, OSError, ValueError):
        pass
    return {"status": "unreadable"}


def verify_storage(project, baseline=None):
    """Only read objects referenced by live pages in the selected project. Never list a bucket."""
    known = _storage_baseline(project, baseline) if baseline else {}
    links = ProjectPage.objects.filter(
        project=project,
        workspace_id=project.workspace_id,
        page__workspace_id=project.workspace_id,
        page__deleted_at=None,
    )
    rows = (
        FileAsset.objects.filter(
            project=project,
            entity_type__in=("WIKI_FILE", "PAGE_DESCRIPTION"),
            is_deleted=False,
            is_uploaded=True,
            is_archived=False,
        )
        .annotate(linked=Exists(links.filter(page_id=OuterRef("page_id"))))
        .values(
            "id",
            "workspace_id",
            "page_id",
            "entity_type",
            "size",
            "storage_metadata",
            "asset",
            "linked",
        )
        .order_by("pk")
    )
    storage = None
    for row in rows.iterator():
        reference = {"id": row["id"], "page": row["page_id"]}
        expected = known.pop(row["id"], None)
        prefix = f"{project.workspace_id}/"
        if row["entity_type"] == "WIKI_FILE":
            prefix += f"wiki/{row['page_id']}/"
        key = row["asset"] or ""
        name = key.removeprefix(prefix)
        if (
            not row["linked"]
            or row["workspace_id"] != project.workspace_id
            or not key.startswith(prefix)
            or name in ("", ".", "..")
            or "/" in name
            or "\\" in name
        ):
            yield {**reference, "status": "invalid_reference"}
            continue
        if storage is None:
            try:
                storage = S3Storage()
                if not storage.aws_storage_bucket_name:
                    raise CommandError("请先配置对象存储桶。")
            except (ValueError, OSError, BotoCoreError, ClientError):
                raise CommandError("无法初始化对象存储，请核对部署配置。") from None
        result = _read_attachment(storage, row)
        if result["status"] == "readable" and baseline:
            if not expected:
                result["status"] = "new_reference"
            elif expected[0] != row["page_id"]:
                result["status"] = "page_changed"
            else:
                result["status"] = "matched" if expected[1] == result["sha256"] else "content_mismatch"
        yield {**reference, **result}
    for pk, (page_id, _) in known.items():
        yield {"id": pk, "page": page_id, "status": "removed_reference"}


def derive(row):
    """The upload filename isn't stored for ZIPs. Inspect the original bytes, not a mutable entry path."""
    raw = bytes(row.source)
    name = "bundle.zip" if is_zipfile(io.BytesIO(raw)) else row.entry
    try:
        package = parse_package(name, raw)
    except ValueError as exc:
        raise CommandError(f"无法解析应用 {row.app_id} 的已存原包。") from exc
    return {
        "entry": package["entry"],
        "html_gzip": gzip.compress(package["html"].encode(), compresslevel=3, mtime=0),
        "terms": package["terms"],
        "term_count": len(package["terms"]),
        "path_count": sum(len(term["paths"]) for term in package["terms"]),
        "warnings": package["warnings"],
    }


def _html(data):
    # Historical gzip headers include a timestamp. Compare the decompressed bytes with a hard bound.
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        return stream.read(MAX_EXPANDED + 1)


def differences(row, package):
    changed = [key for key, value in package.items() if key != "html_gzip" and value != getattr(row, key)]
    try:
        same = _html(row.html_gzip) == _html(package["html_gzip"])
    except (OSError, EOFError, zlib.error):
        same = False
    if not same:
        changed.append("html_gzip")
    return changed


def _authorize(project, actor, owner):
    # Follow the same lock order as the interactive publisher.
    workspace = (
        WorkspaceMember.objects.select_for_update(of=("self",))
        .filter(
            workspace_id=project.workspace_id,
            member_id=actor,
            is_active=True,
            member__is_active=True,
            workspace__deleted_at=None,
            role__gte=ROLE.MEMBER.value,
        )
        .first()
    )
    member = (
        ProjectMember.objects.select_for_update(of=("self",))
        .filter(
            workspace_id=project.workspace_id,
            project=project,
            member_id=actor,
            is_active=True,
            role__gte=ROLE.MEMBER.value,
            project__deleted_at=None,
            project__archived_at=None,
            project__page_view=True,
        )
        .first()
    )
    if not workspace or not member:
        raise CommandError("当前操作人没有此工作区及 Wiki 的有效写权限。")
    if owner != actor and min(workspace.role, member.role) < ROLE.ADMIN.value:
        raise CommandError("仅应用所有者或同时管理工作区及 Wiki 的管理员可执行此操作。")


@transaction.atomic
def replace_release(current, actor, package, target=None):
    """Publish an immutable successor. The previous release remains available for audit and recovery."""
    project = current.project
    _authorize(project, actor, current.owner_id)
    rows = WikiApplicationVersion.objects.select_for_update().filter(
        project=project,
        app_id=current.app_id,
        published_at__isnull=False,
    )
    locked = rows.filter(pk=current.pk, current=True).first()
    if not locked or locked.updated_at != current.updated_at or locked.owner_id != current.owner_id:
        raise CommandError("发布版本已发生变化，必须重新核对当前版本。")
    source = locked
    if target is not None:
        source = rows.filter(
            pk=target.pk,
            current=False,
            owner_id=locked.owner_id,
            is_private=locked.is_private,
            published_at__lte=locked.published_at,
            updated_at=target.updated_at,
        ).first()
        if not source or bytes(source.source) != bytes(target.source) or differences(source, package):
            raise CommandError("待回退版本无效或已发生变化。")
        # Retain the exact archived gzip bytes, including the release's original gzip header.
        package = {**package, "html_gzip": source.html_gzip}
    elif bytes(current.source) != bytes(locked.source):
        raise CommandError("原包内容已变化，请重新核对版本。")
    rows.filter(pk=locked.pk).update(current=False)
    replacement = WikiApplicationVersion(
        project=project,
        app_id=locked.app_id,
        based_on=locked.pk,
        owner_id=locked.owner_id,
        is_private=locked.is_private,
        title=source.title,
        source=source.source,
        current=True,
        published_at=timezone.now(),
        created_by_id=actor,
        updated_by_id=actor,
        **package,
    )
    replacement.save(force_insert=True, disable_auto_set_user=True)
    return replacement
