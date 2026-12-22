# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient
from plane.db.models import APIToken, Page, PageVersion, Project, ProjectMember


@pytest.mark.django_db
def test_wiki_access_and_update(workspace, create_user):
    project = Project.objects.create(workspace=workspace, name="团队 Wiki", identifier="WIKI", page_view=True)
    token = APIToken.objects.create(user=create_user)
    client = APIClient()
    url = f"/api/v1/workspaces/{workspace.slug}/pages/"
    assert client.get(url).status_code in (401, 403)
    client.credentials(HTTP_X_API_KEY=token.token)
    assert client.get(url).status_code == 403
    membership = ProjectMember.objects.create(project=project, workspace=workspace, member=create_user, role=15)
    assert client.get(url).json()["results"] == []
    result = client.post(url, {"name": "指南", "description_html": "<p>初稿</p>"}, format="json")
    assert result.status_code == 201, result.content
    uid = result.json()["id"]
    detail = f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/pages/{uid}/"
    assert client.get(detail).json()["name"] == "指南"
    assert client.put(detail, {"description_html": "<p>修订</p>"}, format="json").status_code == 200
    assert "修订" in client.get(detail).json()["description_html"]
    assert "初稿" in PageVersion.objects.get(page_id=uid).description_html
    assert client.post(detail + "wiki-files/", {"file": SimpleUploadedFile("x.exe", b"abc")}).status_code == 400
    Page.objects.filter(pk=uid).update(is_locked=True)
    assert client.put(detail, {"name": "重命名"}, format="json").status_code == 409
    ProjectMember.objects.filter(pk=membership.pk).update(is_active=False)
    assert client.get(detail).status_code == 403


@pytest.mark.django_db
def test_wiki_session_upload_and_range(workspace,create_user,mocker,settings):
    settings.DATA_UPLOAD_MAX_MEMORY_SIZE=5242880
    project = Project.objects.create(workspace=workspace, name="团队 Wiki", identifier="WIKI", page_view=True)
    ProjectMember.objects.create(project=project,workspace=workspace,member=create_user,role=20)
    client=APIClient()
    client.credentials(HTTP_X_API_KEY=APIToken.objects.create(user=create_user).token)
    base=f"/api/v1/workspaces/{workspace.slug}/projects/{project.id}/pages/"
    uid=client.post(base,{"name":"附件","description_html":"<p>内容</p>"},format="json").json()["id"]
    files=f"{base}{uid}/wiki-files/"
    storage=mocker.patch("plane.api.views.wiki.S3Storage").return_value.s3_client
    session=APIClient()
    session.force_login(create_user)
    upload=session.post(files,{"file":SimpleUploadedFile("演示.mp4",b"\0\0\0\x18ftyp"+bytes(6*1024*1024))})
    assert upload.status_code == 201, upload.content[:200]
    storage.upload_fileobj.assert_called_once()
    file_url=files+upload.json()["id"]+"/"
    assert len(client.get(files).json())==1
    assert APIClient().get(file_url).status_code in (401,403)
    body=mocker.Mock()
    body.iter_chunks.return_value=[b"ftyp"]
    storage.get_object.return_value={"Body":body,"ContentLength":4,"ContentRange":"bytes 4-7/6291464"}
    result=session.get(file_url,HTTP_RANGE="bytes=4-7")
    assert result.status_code==206
    assert b"".join(result.streaming_content)==b"ftyp"
    assert storage.get_object.call_args.kwargs["Range"]=="bytes=4-7"
