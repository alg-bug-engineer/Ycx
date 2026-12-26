# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import gzip
import json
import os
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZipFile

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone
from rest_framework.test import APIClient

from plane.db.models import (
    FileAsset,
    Issue,
    IssueComment,
    Page,
    PageVersion,
    Project,
    ProjectMember,
    ProjectPage,
    State,
    User,
    WikiApplicationVersion,
    WikiComment,
    WikiReview,
    WorkspaceMember,
)
from plane.utils import llm
from plane.utils.issue_result import RESULT_SOURCE
from plane.utils.wiki_documents import block_anchor
from plane.utils.wiki_operations import derive, replace_release
from plane.utils.wiki_package import parse_package

pytestmark = [pytest.mark.unit, pytest.mark.django_db]


@pytest.fixture
def wiki(workspace, create_user):
    project = Project.objects.create(workspace=workspace, name="团队 Wiki", identifier="WIKI", page_view=True)
    ProjectMember.objects.create(workspace=workspace, project=project, member=create_user, role=20)
    return project


def _call(wiki, action, *args):
    output = StringIO()
    call_command("wiki_operations", action, "--workspace", wiki.workspace.slug, *map(str, args), stdout=output)
    return [json.loads(line) for line in output.getvalue().splitlines()]


def _release(wiki, user, text, *, number=1, previous=None, private=False, archive=False):
    raw = f'<h1 id="term">{text}</h1>'.encode()
    name = "app.html"
    if archive:
        stream = BytesIO()
        with ZipFile(stream, "w") as bundle:
            bundle.writestr("static/index.html", raw)
        name, raw = "app.zip", stream.getvalue()
    parsed = parse_package(name, raw)
    if previous:
        WikiApplicationVersion.objects.filter(pk=previous.pk).update(current=False)
    return WikiApplicationVersion.objects.create(
        project=wiki,
        owner=user,
        app_id=UUID(int=number),
        based_on=previous.pk if previous else None,
        title=text,
        is_private=private,
        current=True,
        published_at=timezone.now(),
        source=raw,
        entry=parsed["entry"],
        html_gzip=gzip.compress(parsed["html"].encode(), mtime=10),
        terms=parsed["terms"],
        term_count=1,
        path_count=0,
    )


def _write(user):
    return ("--apply", "--actor", user.pk)


def _rollback(current, target):
    return ("--app", current.app_id, "--expected", current.pk, "--target", target.pk)


def test_inventory_covers_links_attachments_reviews_and_permissions_without_content(wiki, create_user):
    workspace = wiki.workspace
    page = Page.objects.create(
        workspace=workspace, owned_by=create_user, name="私密测试页面", access=Page.PRIVATE_ACCESS, is_locked=True
    )
    link = ProjectPage.objects.create(project=wiki, workspace=workspace, page=page)
    PageVersion.objects.create(page=page, workspace=workspace, owned_by=create_user, description_html="<p>记录</p>")
    FileAsset.objects.create(
        page=page, workspace=workspace, project=wiki, entity_type="WIKI_FILE", is_uploaded=True, asset="no-download"
    )
    WikiComment.objects.create(
        project=wiki, page=page, author=create_user, anchor="wiki-block-0-00000000", body="禁止导出评论"
    )
    state = State.objects.create(project=wiki, workspace=workspace, group="completed", name="Done")
    issue = Issue.objects.create(project=wiki, workspace=workspace, state=state, name="来源")
    WikiReview.objects.create(
        project=wiki,
        issue=issue,
        kind="update",
        status="pending",
        target_id=page.pk,
        target_private=True,
        source_text="禁止导出建议",
    )
    _release(wiki, create_user, "禁止导出词条", archive=True, private=True)
    (counts,) = _call(wiki, "inventory")
    assert counts["documents"] == counts["private_documents"] == counts["document_versions"] == counts["locked"] == 1
    assert counts["comments"] == counts["private_applications"] == counts["active_attachments"] == 1
    assert counts["reviews"] == {"pending": 1} and counts["attachments"] == {"WIKI_FILE": 1}
    assert counts["project_roles"] == {"20": 1} and counts["problems"] == {}
    assert all(s not in str(counts) for s in ("禁止导出", "私密测试", "no-download", create_user.email))
    assert _call(wiki, "check")[-1]["differences"] == 0
    ProjectPage.objects.filter(pk=link.pk).delete()
    problems = _call(wiki, "inventory")[0]["problems"]
    assert problems["invalid_attachments"] == problems["orphan_comments"] == problems["missing_review_targets"] == 1
    with pytest.raises(CommandError, match="核验未通过"):
        _call(wiki, "check")


def test_batched_rebuild_is_dry_by_default_resumable_and_idempotent(wiki, create_user):
    first = _release(wiki, create_user, "甲", number=1, archive=True)
    second = _release(wiki, create_user, "乙", number=2, private=True)
    WikiApplicationVersion.objects.filter(project=wiki).update(term_count=99, terms=[], html_gzip=b"damaged")
    with pytest.raises(CommandError, match="核验"):
        _call(wiki, "check")
    preview = _call(wiki, "rebuild")
    assert preview[-1]["differences"] == 2
    assert set(preview[0]["fields"]) == {"html_gzip", "terms", "term_count"}
    assert WikiApplicationVersion.objects.count() == 2
    start = _call(wiki, "rebuild", "--limit", 1, *_write(create_user))
    assert start[-1]["changed"] == 1 and start[-1]["cursor"] == str(first.app_id)
    assert WikiApplicationVersion.objects.get(pk=second.pk).current
    end = _call(wiki, "rebuild", "--after", first.app_id, *_write(create_user))
    assert end[-1]["changed"] == 1 and end[-1]["cursor"] == str(second.app_id)
    assert _call(wiki, "rebuild", *_write(create_user))[-1]["changed"] == 0
    assert WikiApplicationVersion.objects.count() == 4
    assert _call(wiki, "check")[-1]["differences"] == 0
    for previous in (first, second):
        current = WikiApplicationVersion.objects.get(app_id=previous.app_id, current=True)
        assert current.based_on == previous.pk
        assert current.created_by_id == current.updated_by_id == create_user.pk
        assert current.owner == previous.owner and current.is_private == previous.is_private
        assert current.terms[0]["text"] == previous.title and current.term_count == 1
        assert current.source == previous.source
        assert previous.title in gzip.decompress(current.html_gzip).decode()
        assert WikiApplicationVersion.objects.get(pk=previous.pk).terms == []


def test_invalid_original_stops_without_losing_the_prior_committed_batch(wiki, create_user):
    first = _release(wiki, create_user, "甲", number=1)
    broken = _release(wiki, create_user, "乙", number=2)
    third = _release(wiki, create_user, "丙", number=3)
    WikiApplicationVersion.objects.filter(project=wiki).update(path_count=19)
    WikiApplicationVersion.objects.filter(pk=broken.pk).update(source=b"")
    with pytest.raises(CommandError, match="原包"):
        _call(wiki, "rebuild", *_write(create_user))
    assert not WikiApplicationVersion.objects.get(pk=first.pk).current
    assert WikiApplicationVersion.objects.get(pk=broken.pk).current
    assert WikiApplicationVersion.objects.get(pk=third.pk).current
    WikiApplicationVersion.objects.filter(pk=broken.pk).update(source=broken.source)
    resumed = _call(wiki, "rebuild", "--after", first.app_id, *_write(create_user))
    assert resumed[-1]["processed"] == resumed[-1]["changed"] == 2


def test_rollback_creates_a_new_audited_release_and_rejects_stale_retries(wiki, create_user):
    target = _release(wiki, create_user, "旧版", private=True, archive=True)
    current = _release(wiki, create_user, "新版本", private=True, previous=target)
    args = _rollback(current, target)
    assert _call(wiki, "rollback", *args)[0]["event"] == "would_rollback"
    assert WikiApplicationVersion.objects.get(current=True) == current
    result = _call(wiki, "rollback", *args, *_write(create_user))[0]
    restored = WikiApplicationVersion.objects.get(current=True)
    assert result["version"] == str(restored.pk) and result["actor"] == str(create_user.pk)
    assert restored.pk not in [current.pk, target.pk] and restored.based_on == current.pk
    assert restored.title == target.title and restored.entry == target.entry
    assert restored.terms == target.terms and restored.html_gzip == target.html_gzip
    assert restored.is_private and restored.owner_id == current.owner_id
    assert restored.created_by_id == restored.updated_by_id == create_user.pk
    assert len(_call(wiki, "versions", "--app", current.app_id)) == 3
    with pytest.raises(CommandError, match="预期版本"):
        _call(wiki, "rollback", *args, *_write(create_user))
    with pytest.raises(CommandError, match="--expected"):
        _call(wiki, "rollback", "--app", current.app_id, "--target", target.pk, *_write(create_user))
    with pytest.raises(CommandError, match="--actor"):
        _call(wiki, "rollback", *_rollback(restored, current), "--apply")
    assert WikiApplicationVersion.objects.get(current=True) == restored


def test_reject_damaged_cross_app_and_different_privacy_targets(wiki, create_user):
    first = _release(wiki, create_user, "旧版")
    current = _release(wiki, create_user, "当前", previous=first)
    other = _release(wiki, create_user, "其他应用", number=9)
    with pytest.raises(CommandError, match="历史发布"):
        _call(wiki, "rollback", *_rollback(current, other), *_write(create_user))
    WikiApplicationVersion.objects.filter(pk=first.pk).update(is_private=True)
    with pytest.raises(CommandError, match="历史发布"):
        _call(wiki, "rollback", *_rollback(current, first), *_write(create_user))
    WikiApplicationVersion.objects.filter(pk=first.pk).update(is_private=False, terms=[])
    with pytest.raises(CommandError, match="原包"):
        _call(wiki, "rollback", *_rollback(current, first), *_write(create_user))
    assert WikiApplicationVersion.objects.get(app_id=current.app_id, current=True) == current


def test_failure_is_atomic_and_member_cannot_repair_someone_elses_release(wiki, create_user, mocker):
    first = _release(wiki, create_user, "旧版")
    current = _release(wiki, create_user, "当前", previous=first)
    member = User.objects.create(username="other-operator", email="other-operator@example.test")
    WorkspaceMember.objects.create(workspace=wiki.workspace, member=member, role=15)
    ProjectMember.objects.create(workspace=wiki.workspace, project=wiki, member=member, role=15)
    args = _rollback(current, first)
    with pytest.raises(CommandError, match="管理员"):
        _call(wiki, "rollback", *args, *_write(member))
    with pytest.raises(CommandError, match="写权限"):
        _call(wiki, "rollback", *args, "--actor", uuid4(), "--apply")
    with pytest.raises(CommandError, match="版本已发生变化"):
        replace_release(first, create_user.id, derive(first))
    mocker.patch.object(WikiApplicationVersion, "save", side_effect=RuntimeError("interrupted"))
    with pytest.raises(RuntimeError, match="interrupted"):
        _call(wiki, "rollback", *args, *_write(create_user))
    assert WikiApplicationVersion.objects.get(current=True) == current
    assert WikiApplicationVersion.objects.count() == 2


def test_duplicate_import_of_current_app_is_a_noop_but_title_can_change(wiki, session_client):
    base = f"/api/v1/workspaces/{wiki.workspace.slug}/wiki-apps/"

    def publish(title, app=None):
        data = {"file": SimpleUploadedFile("doc.html", b"<p>same package</p>")}
        if app:
            data["app_id"] = app
        preview = session_client.post(base + "preview/", data, format="multipart")
        assert preview.status_code == 201
        details = {"version": preview.json()["version"], "title": title, "is_private": False}
        result = session_client.post(base + "publish/", details, format="json")
        assert result.status_code == 200, result.content[:180]
        return result.json()

    original = publish("说明")
    repeated = publish("说明", original["id"])
    assert repeated == original and WikiApplicationVersion.objects.count() == 1
    renamed = publish("说明新版", original["id"])
    assert renamed["version"] != original["version"] and renamed["title"] == "说明新版"
    assert publish("说明新版")["id"] != original["id"]
    assert WikiApplicationVersion.objects.count() == 3


def test_inventory_reports_cycles_role_drift_and_missing_review_evidence(wiki, create_user):
    workspace = wiki.workspace
    page = Page.objects.create(workspace=workspace, owned_by=create_user)
    ProjectPage.objects.create(project=wiki, workspace=workspace, page=page)
    Page.objects.filter(pk=page.pk).update(parent_id=page.pk)
    state = State.objects.create(project=wiki, workspace=workspace, group="completed", name="Done")
    issue = Issue.objects.create(project=wiki, workspace=workspace, state=state, name="来源")
    WikiReview.objects.create(
        project=wiki, issue=issue, kind="update", status="pending", target_id=page.pk, source_comment_id=uuid4()
    )
    row = _release(wiki, create_user, "甲")
    WikiApplicationVersion.objects.filter(pk=row.pk).update(based_on=row.pk)
    WorkspaceMember.objects.filter(workspace=workspace, member=create_user).update(role=5)
    (counts,) = _call(wiki, "inventory")
    problems = counts["problems"]
    assert problems["parent_cycles"] == problems["version_cycles"] == 1
    assert problems["guest_role_conflicts"] == problems["missing_review_comments"] == 1
    with pytest.raises(CommandError, match="核验"):
        _call(wiki, "check")


def test_rebuild_records_operator_separately_from_application_owner(wiki, create_user):
    owner = User.objects.create(username="app-owner", email="app-owner@example.test")
    WorkspaceMember.objects.create(workspace=wiki.workspace, member=owner, role=15)
    ProjectMember.objects.create(workspace=wiki.workspace, project=wiki, member=owner, role=15)
    row = _release(wiki, owner, "私密内容", private=True)
    WikiApplicationVersion.objects.filter(pk=row.pk).update(term_count=0)
    _call(wiki, "rebuild", "--app", row.app_id, *_write(create_user))
    rebuilt = WikiApplicationVersion.objects.get(current=True)
    assert rebuilt.created_by_id == create_user.pk
    assert rebuilt.owner_id == owner.pk and rebuilt.is_private
    assert rebuilt.based_on == row.pk
    assert "私密内容" not in str(_call(wiki, "versions"))
    assert _call(wiki, "check")[-1]["differences"] == 0


def _seed_existing_wiki(wiki, user):
    workspace = wiki.workspace
    admin = User.objects.create(username="maintenance-admin", email="maintenance-admin@example.test")
    WorkspaceMember.objects.create(workspace=workspace, member=admin, role=20)
    ProjectMember.objects.create(workspace=workspace, project=wiki, member=admin, role=20)
    page = Page.objects.create(workspace=workspace, owned_by=user, name="普通文档", description_html="<p>普通正文</p>")
    private = Page.objects.create(
        workspace=workspace,
        owned_by=user,
        name="私密文档",
        description_html="<p>私有正文</p>",
        access=Page.PRIVATE_ACCESS,
        is_locked=True,
        parent=page,
    )
    for item in (page, private):
        ProjectPage.objects.create(project=wiki, workspace=workspace, page=item)
    PageVersion.objects.create(page=private, workspace=workspace, owned_by=user, description_html="<p>修订前</p>")
    FileAsset.objects.create(
        page=private, workspace=workspace, project=wiki, entity_type="WIKI_FILE", is_uploaded=True, asset="fixture-only"
    )
    WikiComment.objects.create(
        page=private, project=wiki, author=user, anchor=block_anchor(0, "私有正文"), body="保留讨论"
    )
    state = State.objects.create(project=wiki, workspace=workspace, name="Done", group="completed")
    issue = Issue.objects.create(project=wiki, workspace=workspace, name="交付示例", state=state)
    evidence = IssueComment.objects.create(
        issue=issue, project=wiki, workspace=workspace, external_source=RESULT_SOURCE, comment_html="<p>交付说明。</p>"
    )
    WikiReview.objects.create(
        project=wiki,
        issue=issue,
        kind="update",
        status="pending",
        source_comment_id=evidence.pk,
        target_id=private.pk,
        target_private=True,
        source_text="待核对",
        history=[{"action": "queued"}],
    )
    return admin


def _snapshot_existing_wiki():
    models = (
        Page,
        PageVersion,
        ProjectPage,
        FileAsset,
        WikiComment,
        WikiReview,
        IssueComment,
        WorkspaceMember,
        ProjectMember,
    )
    return {model.__name__: list(model.objects.order_by("pk").values()) for model in models}


@pytest.mark.skipif(not os.getenv("WIKI_TEST_DISPATCH_ZIP"), reason="Optional offline release fixture")
def test_dispatch_zip_operations_on_existing_private_wiki(wiki, create_user, session_client, settings, mocker):
    """Exercise actual imports and recovery in Django. No browser, task queue or AI service is needed."""
    settings.WIKI_PREVIEW_ENABLED = True
    settings.WIKI_ANSWERS_ENABLED = True
    settings.WIKI_MAINTENANCE_ENABLED = False
    config = mocker.patch.object(llm, "get_llm_config", side_effect=AssertionError("Unexpected model access"))
    mocker.patch.object(llm, "chat_completion", side_effect=AssertionError("Unexpected model call"))
    admin = _seed_existing_wiki(wiki, create_user)
    operator = APIClient()
    operator.force_login(admin)
    before = _snapshot_existing_wiki()
    raw = Path(os.environ["WIKI_TEST_DISPATCH_ZIP"]).read_bytes()
    base = f"/api/v1/workspaces/{wiki.workspace.slug}/wiki-apps/"
    ids = {"l-ptwo", "l-imminent", "l-bn-soon"}

    def publish(filename, payload, app_id=None):
        data = {"file": SimpleUploadedFile(filename, payload)}
        if app_id:
            data["app_id"] = str(app_id)
        draft = session_client.post(base + "preview/", data, format="multipart")
        assert draft.status_code == 201
        title = "调度百科" if filename.endswith(".zip") else "替换版"
        fields = {"version": draft.json()["version"], "title": title, "is_private": True}
        release = session_client.post(base + "publish/", fields, format="json")
        assert release.status_code == 200
        return WikiApplicationVersion.objects.get(pk=release.json()["version"], current=True)

    original = publish("dispatch-wiki.zip", raw)
    html_digest = sha256(gzip.decompress(original.html_gzip)).digest()

    def verify(release):
        assert release.app_id == original.app_id and release.owner == create_user and release.is_private
        assert release.entry == "dispatch-wiki/index.html" and not release.warnings
        assert (release.term_count, release.path_count) == (564, 1358)
        assert len(release.terms) == 564 and sum(len(term["paths"]) for term in release.terms) == 1358
        assert release.terms == original.terms
        assert sha256(release.source).digest() == sha256(raw).digest()
        assert sha256(gzip.decompress(release.html_gzip)).digest() == html_digest
        query = {"question": os.environ["WIKI_TEST_AMBIGUOUS_QUERY"], "scope": "wiki"}
        result = session_client.post(base + "ask/", query, format="json").json()
        assert result["status"] == "ambiguous"
        assert {row["term_id"] for row in result["citations"]} == ids
        assert {row["version"] for row in result["citations"]} == {str(release.pk)}
        for key in sorted(ids):
            url = f"{base}{release.app_id}/?term={key}&track_visit=false"
            detail = session_client.get(url).json()
            assert detail["anchor"] == f"view=link&id={key}" and detail["version"] == str(release.pk)
            assert sha256(detail["html"].encode()).digest() == html_digest
        # The operator has both administrative roles, but gets no private application access.
        assert operator.get(base).json() == []
        assert operator.get(f"{base}{release.app_id}/").status_code == 404
        assert operator.post(base + "ask/", query, format="json").json()["citations"] == []
        assert _snapshot_existing_wiki() == before

    verify(original)
    duplicate = publish("dispatch-wiki.zip", raw, original.app_id)
    assert duplicate.pk == original.pk and WikiApplicationVersion.objects.count() == 1
    (stock,) = _call(wiki, "inventory")
    assert stock["documents"] == 2 and stock["private_documents"] == stock["locked"] == 1
    assert stock["comments"] == stock["document_versions"] == stock["active_attachments"] == 1
    assert stock["reviews"] == {"pending": 1} and stock["project_roles"] == {"20": 2}
    assert stock["problems"] == {} and stock["drafts"] == 0 and stock["releases"] == 1

    # Corrupt only derived fields in this test transaction. Never modify the input archive.
    WikiApplicationVersion.objects.filter(pk=original.pk).update(
        terms=[], term_count=0, path_count=0, html_gzip=gzip.compress(b"<p>stale</p>")
    )
    with pytest.raises(CommandError, match="核验"):
        _call(wiki, "check")
    dry = _call(wiki, "rebuild", "--app", original.app_id)
    assert set(dry[0]["fields"]) == {"terms", "term_count", "path_count", "html_gzip"}
    repair = _call(wiki, "rebuild", "--app", original.app_id, *_write(admin))
    assert repair[-1]["changed"] == 1
    rebuilt = WikiApplicationVersion.objects.get(current=True)
    assert rebuilt.based_on == original.pk and rebuilt.created_by_id == admin.pk
    verify(rebuilt)
    assert _call(wiki, "rebuild", *_write(admin))[-1]["changed"] == 0
    assert _call(wiki, "check")[-1]["differences"] == 0

    interim = publish("temporary.html", b'<h1 id="new">Temporary</h1>', original.app_id)
    assert interim.based_on == rebuilt.pk and interim.term_count == 1
    assert session_client.get(f"{base}{original.app_id}/?term=l-ptwo").status_code == 404
    args = _rollback(interim, rebuilt)
    assert _call(wiki, "rollback", *args)[0]["event"] == "would_rollback"
    recovery = _call(wiki, "rollback", *args, *_write(admin))[0]
    restored = WikiApplicationVersion.objects.get(current=True)
    assert restored.based_on == interim.pk and str(restored.pk) == recovery["version"]
    assert restored.created_by_id == restored.updated_by_id == admin.pk
    assert bytes(restored.html_gzip) == bytes(rebuilt.html_gzip)
    verify(restored)
    with pytest.raises(CommandError, match="预期版本"):
        _call(wiki, "rollback", *args, *_write(admin))
    versions = _call(wiki, "versions", "--app", original.app_id)
    assert len(versions) == 4 and sum(row["current"] for row in versions) == 1
    checked = _call(wiki, "check")
    assert checked[0]["problems"] == {} and checked[-1]["differences"] == 0
    config.assert_not_called()


def _storage_check(wiki, *args, failure=False):
    out = StringIO()

    def run():
        call_command(
            "wiki_operations",
            "check",
            "--workspace",
            wiki.workspace.slug,
            "--verify-storage",
            *map(str, args),
            stdout=out,
        )

    if failure:
        with pytest.raises(CommandError, match="核验未通过"):
            run()
    else:
        run()
    rows = [json.loads(line) for line in out.getvalue().splitlines()]
    summary = rows[-1]
    assert summary["event"] == "storage_summary"
    assert bool(summary["failures"]) is failure
    return rows


def _storage_page(wiki, owner):
    page = Page.objects.create(workspace=wiki.workspace, owned_by=owner, name="私有附件", access=Page.PRIVATE_ACCESS)
    ProjectPage.objects.create(project=wiki, workspace=wiki.workspace, page=page)
    return page


def test_storage_check_requires_explicit_opt_in_and_valid_scope(wiki, create_user, mocker, tmp_path):
    page = _storage_page(wiki, create_user)
    FileAsset.objects.create(
        page=page,
        workspace=wiki.workspace,
        project=wiki,
        entity_type="WIKI_FILE",
        is_uploaded=True,
        asset=f"{uuid4()}/wiki/{page.id}/other-file",
    )
    factory = mocker.patch("plane.utils.wiki_operations.S3Storage")
    _call(wiki, "inventory")
    _call(wiki, "check")
    with pytest.raises(CommandError, match="verify-storage"):
        _call(wiki, "rebuild", "--verify-storage")
    with pytest.raises(CommandError, match="verify-storage"):
        _call(wiki, "check", "--storage-baseline", "not-a-baseline")
    baseline = tmp_path / "untrusted.jsonl"
    baseline.write_text('{"event":"storage_summary","workspace":"another-team"}\n')
    with pytest.raises(CommandError, match="基线"):
        _call(wiki, "check", "--verify-storage", "--storage-baseline", baseline)
    data = _storage_check(wiki, failure=True)
    assert data[-1]["counts"] == {"invalid_reference": 1}
    assert "other-file" not in str(data)
    factory.assert_not_called()


def test_storage_check_uses_get_only_and_distinguishes_permission_failure(wiki, create_user, mocker, tmp_path):
    from botocore.exceptions import ClientError
    from botocore.response import StreamingBody

    page = _storage_page(wiki, create_user)
    key = f"{wiki.workspace_id}/wiki/{page.id}/private-file"
    row = FileAsset.objects.create(
        page=page,
        workspace=wiki.workspace,
        project=wiki,
        entity_type="WIKI_FILE",
        is_uploaded=True,
        asset=key,
        size=6,
    )
    client = mocker.Mock(spec=["get_object"])
    storage = mocker.patch("plane.utils.wiki_operations.S3Storage").return_value
    storage.s3_client = client
    storage.aws_storage_bucket_name = "fixture-bucket"
    raw = BytesIO(b"secret")
    client.get_object.return_value = {"Body": StreamingBody(raw, 6), "ContentLength": 6}
    result = _storage_check(wiki)
    assert raw.closed and result[-1]["counts"] == {"readable": 1}
    assert "secret" not in str(result) and key not in str(result) and "fixture-bucket" not in str(result)
    client.get_object.assert_called_once_with(Bucket="fixture-bucket", Key=key)
    baseline = tmp_path / "before.jsonl"
    baseline.write_text("".join(json.dumps(record) + "\n" for record in result))
    client.get_object.side_effect = ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "Private error details"}}, "GetObject"
    )
    blocked = _storage_check(wiki, failure=True)
    assert "Private error" not in str(blocked) and blocked[-1]["counts"] == {"unreadable": 1}
    FileAsset.objects.filter(pk=row.pk).update(is_deleted=True)
    gone = _storage_check(wiki, "--storage-baseline", baseline, failure=True)
    assert gone[-1]["counts"] == {"removed_reference": 1}
    assert client.get_object.call_count == 2


@pytest.mark.skipif(os.getenv("WIKI_TEST_LOOPBACK_S3") != "1", reason="Requires a disposable loopback S3 server")
def test_loopback_storage_upload_range_and_integrity(wiki, create_user, session_client, monkeypatch, tmp_path):
    """Only the disposable S3 fixture writes objects. The maintenance command issues GETs only."""
    from plane.settings.storage import S3Storage

    bucket = f"wiki-s3-test-{uuid4().hex}"
    for name, value in {
        "AWS_S3_ENDPOINT_URL": "http://127.0.0.1:51842",
        "AWS_REGION": "us-east-1",
        "AWS_ACCESS_KEY_ID": "wiki-local-s3",
        "AWS_SECRET_ACCESS_KEY": "wiki-local-s3-temporary-key",
        "AWS_S3_BUCKET_NAME": bucket,
        "AWS_EC2_METADATA_DISABLED": "true",
        "AWS_CONFIG_FILE": os.devnull,
        "AWS_SHARED_CREDENTIALS_FILE": os.devnull,
        "AWS_REQUEST_CHECKSUM_CALCULATION": "when_required",
        "AWS_RESPONSE_CHECKSUM_VALIDATION": "when_required",
        "NO_PROXY": "127.0.0.1",
        "no_proxy": "127.0.0.1",
    }.items():
        monkeypatch.setenv(name, value)
    s3 = S3Storage().s3_client
    assert s3.meta.endpoint_url == "http://127.0.0.1:51842"
    s3.create_bucket(Bucket=bucket)
    try:
        page = _storage_page(wiki, create_user)
        files = f"/api/v1/workspaces/{wiki.workspace.slug}/projects/{wiki.pk}/pages/{page.pk}/wiki-files/"
        # A synthetic binary marker, not a production video.
        content = b"\x00\x00\x00\x18ftyp" + bytes(range(256)) * 4096
        upload = SimpleUploadedFile("probe.mp4", content, content_type="video/mp4")
        response = session_client.post(files, {"file": upload}, format="multipart")
        assert response.status_code == 201, response.content[:120]
        asset = FileAsset.objects.get(pk=response.json()["id"])
        download = f"{files}{asset.pk}/"
        actual = session_client.get(download)
        assert actual.status_code == 200 and actual["Cache-Control"] == "private, no-store"
        assert b"".join(actual.streaming_content) == content
        partial = session_client.get(download, HTTP_RANGE="bytes=4-7")
        assert partial.status_code == 206 and partial["Content-Range"] == f"bytes 4-7/{len(content)}"
        assert b"".join(partial.streaming_content) == b"ftyp"
        reader = User.objects.create(email="s3-reader@example.test", username="s3-reader")
        WorkspaceMember.objects.create(workspace=wiki.workspace, member=reader, role=15)
        ProjectMember.objects.create(project=wiki, workspace=wiki.workspace, member=reader, role=15)
        other = APIClient()
        other.force_login(reader)
        assert other.get(download).status_code in (403, 404)

        # Editor resources have a separate namespace and may have a declared maximum, not exact size.
        inline = b"synthetic-inline-data"
        inline_key = f"{wiki.workspace_id}/{uuid4().hex}-inline.png"
        s3.put_object(Bucket=bucket, Key=inline_key, Body=inline)
        FileAsset.objects.create(
            page=page,
            workspace=wiki.workspace,
            project=wiki,
            entity_type="PAGE_DESCRIPTION",
            is_uploaded=True,
            asset=inline_key,
            size=64,
            storage_metadata={"ContentLength": len(inline)},
        )
        previous = _snapshot_existing_wiki()
        rows = _storage_check(wiki)
        assert rows[-1]["counts"] == {"readable": 2}
        hashes = {row["sha256"] for row in rows if row["event"] == "attachment"}
        assert hashes == {sha256(content).hexdigest(), sha256(inline).hexdigest()}
        assert "probe.mp4" not in str(rows) and "inline.png" not in str(rows) and bucket not in str(rows)
        baseline = tmp_path / "baseline.jsonl"
        baseline.write_text("".join(json.dumps(row) + "\n" for row in rows))
        args = ("--storage-baseline", baseline)
        assert _storage_check(wiki, *args)[-1]["counts"] == {"matched": 2}

        key = asset.asset.name
        s3.put_object(Bucket=bucket, Key=key, Body=content[:-1] + b"X")
        changed = _storage_check(wiki, *args, failure=True)
        assert changed[-1]["counts"] == {"matched": 1, "content_mismatch": 1}
        s3.put_object(Bucket=bucket, Key=key, Body=content[:16])
        short = _storage_check(wiki, failure=True)
        assert short[-1]["counts"] == {"readable": 1, "size_mismatch": 1}
        s3.delete_object(Bucket=bucket, Key=key)
        missing = _storage_check(wiki, *args, failure=True)
        assert missing[-1]["counts"] == {"matched": 1, "missing": 1}
        s3.put_object(Bucket=bucket, Key=key, Body=content)
        assert _storage_check(wiki, *args)[-1]["counts"] == {"matched": 2}
        assert _snapshot_existing_wiki() == previous
    finally:
        # This UUID bucket was created by this test on the isolated loopback server.
        for item in s3.list_objects_v2(Bucket=bucket).get("Contents", []):
            s3.delete_object(Bucket=bucket, Key=item["Key"])
        s3.delete_bucket(Bucket=bucket)
