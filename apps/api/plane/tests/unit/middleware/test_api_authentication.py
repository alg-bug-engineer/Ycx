# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""
Unit tests for APIKeyAuthentication.

Covers the access-control guarantees of the external API key authentication:
- a valid token belonging to an active user authenticates successfully
- a valid token is rejected once the underlying user account is deactivated
  (prevents an authentication bypass via a disabled account that still holds
  a previously generated API key)
"""

import pytest
from rest_framework.exceptions import AuthenticationFailed

from plane.api.middleware.api_authentication import APIKeyAuthentication
from plane.db.models import APIToken


@pytest.mark.unit
class TestAPIKeyAuthentication:
    @pytest.mark.django_db
    def test_validate_api_token_authenticates_active_user(self, create_user):
        token = APIToken.objects.create(
            user=create_user, label="Active Token", token="active-user-token"
        )

        user, returned_token = APIKeyAuthentication().validate_api_token(token.token)

        assert user == create_user
        assert returned_token == token.token

    @pytest.mark.django_db
    def test_validate_api_token_rejects_deactivated_user(self, create_user):
        token = APIToken.objects.create(
            user=create_user, label="Stale Token", token="deactivated-user-token"
        )

        # Account is deactivated by an administrator after the token was issued.
        create_user.is_active = False
        create_user.save()

        with pytest.raises(AuthenticationFailed):
            APIKeyAuthentication().validate_api_token(token.token)

    @pytest.mark.django_db
    def test_pair_device(self, create_user, monkeypatch):
        import hashlib
        import secrets

        from django.utils import timezone
        from rest_framework.test import APIClient

        key = "ycx_device_" + secrets.token_hex(32)
        digest = hashlib.sha256(key.encode()).hexdigest()
        payload = {"client": "Codex", "digest": digest}
        path = "/api/users/api-tokens/pair/"
        client = APIClient()
        assert client.post(path, payload).status_code in (401, 403)
        client.force_authenticate(user=create_user)
        assert client.post(path, {**payload, "digest": key}).status_code == 400
        result = client.post(path, payload)
        assert result.status_code == 201
        assert "token" not in result.data
        assert client.post(path, payload).status_code == 409
        device = APIToken.objects.get(pk=result.data["id"])
        auth = APIKeyAuthentication()
        assert auth.validate_api_token(key)[0] == create_user
        for invalid in (digest, device.token, key[:-1]):
            with pytest.raises(AuthenticationFailed):
                auth.validate_api_token(invalid)
        expires = device.expired_at
        assert expires > timezone.now()
        APIToken.objects.filter(pk=device.pk).update(expired_at=timezone.now())
        with pytest.raises(AuthenticationFailed):
            auth.validate_api_token(key)
        APIToken.objects.filter(pk=device.pk).update(expired_at=expires)
        monkeypatch.setattr("plane.db.mixins.soft_delete_related_objects.delay", lambda *args, **kwargs: None)
        device.delete()
        with pytest.raises(AuthenticationFailed):
            auth.validate_api_token(key)
        assert client.post(path, payload).status_code == 409
