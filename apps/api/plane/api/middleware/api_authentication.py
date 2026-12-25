# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import hashlib
import re

# Django imports
from django.utils import timezone
from django.db.models import Q

# Third party imports
from rest_framework import authentication
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied

# Module imports
from plane.db.models import APIToken


class APIKeyAuthentication(authentication.BaseAuthentication):
    """
    Authentication with an API Key
    """

    www_authenticate_realm = "api"
    media_type = "application/json"
    auth_header_name = "X-Api-Key"

    def get_api_token(self, request):
        return request.headers.get(self.auth_header_name)

    def validate_api_token(self, token, workspace_slug=None):
        if token.startswith("ycx_digest_"):
            raise AuthenticationFailed("Given API token is not valid")
        if token.startswith("ycx_device_"):
            if not re.fullmatch(r"ycx_device_[0-9a-f]{64}", token):
                raise AuthenticationFailed("Given API token is not valid")
            token = "ycx_digest_" + hashlib.sha256(token.encode("ascii")).hexdigest()
        try:
            api_token = APIToken.objects.get(
                Q(Q(expired_at__gt=timezone.now()) | Q(expired_at__isnull=True)),
                token=token,
                is_active=True,
                user__is_active=True,
            )
        except APIToken.DoesNotExist:
            raise AuthenticationFailed("Given API token is not valid")

        # Workspace-scoped credentials must not inherit access to every other
        # workspace their owner belongs to. Unscoped routes (users/me) still work.
        if workspace_slug is not None and api_token.workspace_id and api_token.workspace.slug != workspace_slug:
            raise PermissionDenied("This API token does not have access to this workspace.")

        # save api token last used
        api_token.last_used = timezone.now()
        api_token.save(update_fields=["last_used"])
        return (api_token.user, api_token.token)

    def authenticate(self, request):
        token = self.get_api_token(request=request)
        if not token:
            return None

        # Validate the API token
        workspace_slug = request.parser_context.get("kwargs", {}).get("slug")
        user, token = self.validate_api_token(token, workspace_slug=workspace_slug)

        # Mark the underlying Django request, which is the one APITokenLogMiddleware sees
        getattr(request, "_request", request).api_key_authenticated = True
        return user, token
