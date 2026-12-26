# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import json
import logging
from collections import Counter
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from plane.db.models import Project, WikiApplicationVersion
from plane.utils.wiki_operations import derive, differences, inventory, replace_release, verify_storage

logger = logging.getLogger("plane.wiki.operations")


class Command(BaseCommand):
    help = "清点、核验、重建或回退指定工作区的 Wiki。默认只读，逐行输出 JSON。"

    def add_arguments(self, parser):
        parser.add_argument("operation", choices=("inventory", "check", "versions", "rebuild", "rollback"))
        parser.add_argument("--workspace", required=True, help="工作区 slug")
        parser.add_argument("--app", type=UUID, help="稳定的应用 ID")
        parser.add_argument("--actor", type=UUID, help="执行写操作的用户 ID")
        parser.add_argument("--apply", action="store_true", help="实际创建新版本")
        parser.add_argument("--after", type=UUID, help="从该应用 ID 之后继续重建，不重复处理该应用")
        parser.add_argument("--limit", type=int, help="本次最多处理的应用数，仅用于重建")
        parser.add_argument("--expected", type=UUID, help="预期的当前版本 ID")
        parser.add_argument("--target", type=UUID, help="待恢复的历史版本 ID")
        parser.add_argument("--verify-storage", action="store_true", help="仅 check 可用，逐个只读核验 Wiki 附件")
        parser.add_argument("--storage-baseline", help="比对先前可信的附件核验 JSONL，必须同时启用 --verify-storage")

    def emit(self, event, **details):
        record = json.dumps(
            {
                "workspace": self.project.workspace.slug,
                "event": event,
                **details,
            },
            default=str,
            ensure_ascii=False,
            sort_keys=True,
        )
        if event in ("rebuilt", "rolled_back"):
            logger.info("%s", record)
        self.stdout.write(record)
        self.stdout.flush()

    def handle(self, *args, **opts):
        op = opts["operation"]
        if opts["storage_baseline"] is not None and (not opts["verify_storage"] or not opts["storage_baseline"]):
            raise CommandError("指定有效的 --storage-baseline 路径时必须显式启用 --verify-storage。")
        if opts["verify_storage"] and (op != "check" or opts["app"]):
            raise CommandError("--verify-storage 仅用于不限定应用的工作区 check。")
        if opts["apply"] and (op not in ("rebuild", "rollback") or not opts["actor"]):
            raise CommandError("只有重建或回退支持 --apply，必须显式指定 --actor。")
        if op == "rollback" and not (opts["app"] and opts["target"] and opts["expected"]):
            raise CommandError("回退必须指定 --app、--expected 和 --target。")
        if op != "rollback" and (opts["target"] or opts["expected"]):
            raise CommandError("--target 和 --expected 仅用于回退。")
        if opts["app"] and op == "inventory":
            raise CommandError("清点以整个工作区为单位，不接受 --app。")
        if opts["after"] or opts["limit"] is not None:
            if op != "rebuild" or opts["app"] or (opts["limit"] is not None and opts["limit"] < 1):
                raise CommandError("断点和正整数批量限制仅用于工作区批量重建。")
        try:
            self.project = Project.objects.select_related("workspace").get(
                workspace__slug=opts["workspace"],
                workspace__deleted_at=None,
                identifier="WIKI",
            )
        except (Project.DoesNotExist, Project.MultipleObjectsReturned) as exc:
            raise CommandError("未找到唯一的团队 Wiki 项目。") from exc
        self.releases = WikiApplicationVersion.objects.filter(project=self.project, published_at__isnull=False)
        if opts["app"]:
            self.releases = self.releases.filter(app_id=opts["app"])
            if not self.releases.exists():
                raise CommandError("此工作区没有相应的已发布应用。")
        problems = {}
        if op in ("inventory", "check"):
            counts = inventory(self.project)
            self.emit("inventory", **counts)
            problems = counts["problems"]
        if op == "inventory":
            return
        if op == "versions":
            data = self.releases.order_by("app_id", "-published_at", "-pk").values(
                "app_id",
                "id",
                "based_on",
                "current",
                "is_private",
                "owner_id",
                "created_by_id",
                "updated_by_id",
                "published_at",
                "term_count",
                "path_count",
            )
            for row in data.iterator():
                self.emit("version", **row)
            return
        if op == "rollback":
            self.rollback(opts)
            return
        failures = self.scan(opts)
        if opts["verify_storage"]:
            statuses = Counter()
            for item in verify_storage(self.project, opts["storage_baseline"]):
                self.emit("attachment", **item)
                statuses[item["status"]] += 1
            errors = statuses.total() - statuses["readable"] - statuses["matched"]
            self.emit(
                "storage_summary", project=self.project.id, checked=statuses.total(), counts=statuses, failures=errors
            )
            failures += errors
        if op == "check" and (failures or problems):
            raise CommandError("一致性核验未通过，请检查清单中的问题和逐项差异。")

    def rollback(self, opts):
        current = self.releases.filter(pk=opts["expected"], current=True).first()
        if not current:
            raise CommandError("预期版本与当前版本不一致。")
        target = self.releases.filter(
            pk=opts["target"],
            current=False,
            published_at__lte=current.published_at,
            owner_id=current.owner_id,
            is_private=current.is_private,
        ).first()
        if not target:
            raise CommandError("回退目标必须是本应用同一所有者、同一可见范围的历史发布。")
        package = derive(target)
        if differences(target, package):
            raise CommandError("历史发布与原包不一致，已拒绝回退。")
        meta = {"app": current.app_id, "previous": current.pk, "target": target.pk}
        if not opts["apply"]:
            self.emit("would_rollback", **meta)
            return
        new = replace_release(current, opts["actor"], package, target)
        self.emit("rolled_back", **meta, version=new.pk, published_at=new.published_at, actor=opts["actor"])

    def scan(self, opts):
        rows = self.releases.filter(current=True).order_by("app_id")
        if opts["after"]:
            rows = rows.filter(app_id__gt=opts["after"])
        if opts["limit"]:
            rows = rows[: opts["limit"]]
        processed = failures = changed = 0
        cursor = opts["after"]
        for row in rows.iterator(chunk_size=1):
            row.project = self.project
            try:
                package = derive(row)
                drift = differences(row, package)
            except CommandError:
                self.emit("invalid_package", app=row.app_id, version=row.pk, last_success=cursor)
                if opts["operation"] == "rebuild":
                    raise
                failures += 1
                continue
            event = "unchanged"
            meta = {"app": row.app_id, "previous": row.pk, "fields": drift}
            if drift:
                if opts["apply"]:
                    new = replace_release(row, opts["actor"], package)
                    meta.update(version=new.pk, published_at=new.published_at, actor=opts["actor"])
                    event = "rebuilt"
                    changed += 1
                else:
                    event = "drift"
                    failures += 1
            cursor = row.app_id
            processed += 1
            self.emit(event, **meta, cursor=cursor)
        if not processed and not failures and opts["app"]:
            raise CommandError("此应用没有当前发布。")
        self.emit("summary", processed=processed, changed=changed, differences=failures, cursor=cursor)
        return failures
