# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from base64 import b64encode
from datetime import timedelta
from hashlib import sha256
from uuid import uuid4

import pytest
from django.utils import timezone

from plane.db.models import Page, PageVersion, Project, ProjectMember, ProjectPage, User, WorkspaceMember

pytestmark = [pytest.mark.contract, pytest.mark.django_db]


@pytest.fixture
def page(workspace, create_user):
    project = Project.objects.create(workspace=workspace, name="Wiki", identifier="WIKI")
    ProjectMember.objects.create(project=project, workspace=workspace, member=create_user, role=15)
    page = Page.objects.create(
        workspace=workspace,
        owned_by=create_user,
        name="保留标题",
        description_html="<p>当前正文</p>",
        description_binary=b"outdated",
        description_json={"stale": True},
    )
    ProjectPage.objects.create(page=page, project=project, workspace=workspace)
    return page


@pytest.fixture
def version(page):
    return PageVersion.objects.create(
        page=page, workspace=page.workspace, owned_by=page.owned_by, description_html="<p>旧正文</p>"
    )


@pytest.fixture
def base(page):
    return f"/api/workspaces/{page.workspace.slug}/projects/{page.projects.get().pk}/pages/{page.pk}/"


def access(page, action="view"):
    return f"/api/workspaces/{page.workspace.slug}/pages/{page.pk}/live-access/?action={action}"


def restore(client, page, base, version):
    return client.post(
        f"{base}versions/{version.pk}/", {"expected_updated_at": page.updated_at.isoformat()}, format="json"
    )


def test_restore_snapshots_current_body_and_invalidates_previous_live_sessions(session_client, base, page, version):
    before = session_client.get(base + "?track_visit=false").json()
    assert before["live_revision"] is None
    result = restore(session_client, page, base, version)
    assert result.status_code == 200, result.content
    revision = result.json()["live_revision"]
    assert revision
    page.refresh_from_db()
    assert str(page.live_revision) == revision
    assert page.name == "保留标题" and page.description_html == "<p>旧正文</p>"
    assert page.description_binary is None and page.description_json == {}
    assert "旧正文" in page.description_stripped
    backup = PageVersion.objects.filter(page=page).exclude(pk=version.pk).get()
    assert backup.description_html == "<p>当前正文</p>" and bytes(backup.description_binary) == b"outdated"
    assert session_client.get(access(page)).json()["live_revision"] == revision

    binary = base + "description/"
    payload = {"description_html": "<p>协作更新</p>"}
    assert session_client.patch(binary, payload, format="json").status_code == 409
    assert session_client.patch(base, payload, format="json").status_code == 409
    headers = {"HTTP_X_PLANE_LIVE_REVISION": revision}
    assert session_client.patch(binary, payload, format="json", **headers).status_code == 200
    page.refresh_from_db()
    assert page.description_html == payload["description_html"]
    assert restore(session_client, page, base, backup).status_code == 200
    assert session_client.patch(binary, payload, format="json", **headers).status_code == 409
    assert session_client.get(binary, **headers).status_code == 409
    assert session_client.patch(base, {"name": "过期标题"}, format="json", **headers).status_code == 409
    page.refresh_from_db()
    assert page.description_html == "<p>当前正文</p>" and page.name == "保留标题"
    assert str(page.live_revision) != revision


def test_restore_checks_version_scope_and_page_timestamp(session_client, base, page, version):
    url = f"{base}versions/{version.pk}/"
    assert session_client.post(url, {}, format="json").status_code == 400
    other = Page.objects.create(workspace=page.workspace, owned_by=page.owned_by, name="Other")
    foreign = PageVersion.objects.create(page=other, workspace=page.workspace, owned_by=page.owned_by)
    assert restore(session_client, page, base, foreign).status_code == 404
    Page.objects.filter(pk=page.pk).update(updated_at=page.updated_at + timedelta(seconds=1))
    assert restore(session_client, page, base, version).status_code == 409
    assert PageVersion.objects.filter(page=page).count() == 1
    page.refresh_from_db()
    assert page.live_revision is None


@pytest.mark.parametrize("blocked", ["is_locked", "archived_at"])
def test_locked_or_archived_is_read_only_even_for_owner(session_client, base, page, version, blocked):
    Page.objects.filter(pk=page.pk).update(**{blocked: True if blocked == "is_locked" else timezone.localdate()})
    assert session_client.get(access(page)).json()["read_only"] is True
    assert session_client.get(access(page, "edit")).status_code == 404
    assert restore(session_client, page, base, version).status_code == 409
    assert session_client.patch(base + "description/", {"description_html": "x"}, format="json").status_code == 400
    assert PageVersion.objects.filter(page=page).count() == 1


def test_guest_and_revoked_members_cannot_restore_or_store(session_client, base, page, version):
    project = page.projects.get()
    Project.objects.filter(pk=project.pk).update(guest_view_all_features=True)
    user = User.objects.create(username=uuid4().hex, email="subscriber@example.test")
    membership = WorkspaceMember.objects.create(workspace=page.workspace, member=user, role=15)
    role = ProjectMember.objects.create(project=project, workspace=page.workspace, member=user, role=5)
    session_client.force_authenticate(user=user)
    assert session_client.get(access(page)).json()["read_only"] is True
    assert restore(session_client, page, base, version).status_code == 403
    ProjectMember.objects.filter(pk=role.pk).update(role=15)
    assert session_client.get(access(page)).json()["read_only"] is False
    WorkspaceMember.objects.filter(pk=membership.pk).update(is_active=False)
    assert session_client.get(access(page)).status_code == 404
    assert session_client.get(base + "versions/").status_code == 403
    assert session_client.patch(base + "description/", {"description_html": "x"}, format="json").status_code == 403
    assert restore(session_client, page, base, version).status_code == 403


def test_live_saves_keep_the_pre_edit_snapshot_during_a_burst(session_client, base, page):
    for body in ("第一稿", "第二稿"):
        result = session_client.patch(base + "description/", {"description_html": f"<p>{body}</p>"}, format="json")
        assert result.status_code == 200
    assert PageVersion.objects.get(page=page).description_html == "<p>当前正文</p>"
    page.refresh_from_db()
    assert page.description_html == "<p>第二稿</p>"


def commit(client, base, prior, body):
    return client.patch(
        base + "description/",
        {
            "description_binary": b64encode(body.encode()).decode(),
            "description_html": f"<p>{body}</p>",
            "name": f"标题{body}",
        },
        format="json",
        HTTP_X_PLANE_LIVE_BASE=sha256(prior).hexdigest(),
        HTTP_X_PLANE_LIVE_REVISION="",
    )


def test_confirmed_live_edit_precedes_restore_and_rejects_concurrent_replica(session_client, base, page, version):
    assert session_client.get(access(page)).json()["wiki"] is True
    old = bytes(page.description_binary)
    assert commit(session_client, base, old, "编辑内容").status_code == 200
    assert commit(session_client, base, old, "过期副本").status_code == 412
    assert restore(session_client, page, base, version).status_code == 409
    page.refresh_from_db()
    assert page.name == "标题编辑内容" and page.description_html == "<p>编辑内容</p>"
    assert restore(session_client, page, base, version).status_code == 200
    assert commit(session_client, base, b"", "新版本中的旧会话").status_code == 409
    page.refresh_from_db()
    assert page.name == "标题编辑内容" and page.description_html == "<p>旧正文</p>"
    assert PageVersion.objects.filter(page=page, description_html="<p>编辑内容</p>").exists()


@pytest.mark.parametrize("operation", ["lock", "archive", "workspace", "project"])
def test_permission_change_preserves_last_confirmed_body_and_title(session_client, base, page, operation):
    assert commit(session_client, base, bytes(page.description_binary), "已确认").status_code == 200
    if operation in {"lock", "archive"}:
        assert session_client.post(base + operation + "/").status_code in {200, 204}
    elif operation == "workspace":
        WorkspaceMember.objects.filter(workspace=page.workspace, member=page.owned_by).update(is_active=False)
    else:
        ProjectMember.objects.filter(project=page.projects.get(), member=page.owned_by).update(is_active=False)
    assert commit(session_client, base, "已确认".encode(), "未经确认").status_code in {400, 403}
    page.refresh_from_db()
    assert page.name == "标题已确认" and page.description_html == "<p>已确认</p>"
    assert bytes(page.description_binary) == "已确认".encode()
