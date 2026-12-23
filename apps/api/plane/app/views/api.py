# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python import
import re
from datetime import timedelta
from typing import Optional
from uuid import uuid4

from django.db import IntegrityError, transaction
from django.utils import timezone

# Third party
from rest_framework.response import Response
from rest_framework.request import Request
from rest_framework import status

# Module import
from .base import BaseAPIView
from plane.db.models import APIToken
from plane.app.serializers import APITokenSerializer, APITokenReadSerializer


class ApiTokenEndpoint(BaseAPIView):
    def post(self, request: Request) -> Response:
        label = request.data.get("label", str(uuid4().hex))
        description = request.data.get("description", "")
        expired_at = request.data.get("expired_at", None)

        # Check the user type
        user_type = 1 if request.user.is_bot else 0

        api_token = APIToken.objects.create(
            label=label,
            description=description,
            user=request.user,
            user_type=user_type,
            expired_at=expired_at,
        )

        serializer = APITokenSerializer(api_token)
        # Token will be only visible while creating
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def get(self, request: Request, pk: Optional[str] = None) -> Response:
        if pk is None:
            api_tokens = APIToken.objects.filter(user=request.user)
            serializer = APITokenReadSerializer(api_tokens, many=True)
            return Response(serializer.data, status=status.HTTP_200_OK)
        else:
            api_tokens = APIToken.objects.get(user=request.user, pk=pk)
            serializer = APITokenReadSerializer(api_tokens)
            return Response(serializer.data, status=status.HTTP_200_OK)

    def delete(self, request: Request, pk: str) -> Response:
        api_token = APIToken.objects.get(user=request.user, pk=pk)
        api_token.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    def patch(self, request: Request, pk: str) -> Response:
        api_token = APIToken.objects.get(user=request.user, pk=pk)
        serializer = APITokenSerializer(api_token, data=request.data, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response(APITokenReadSerializer(api_token).data, status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class DevicePairEndpoint(BaseAPIView):
    def post(self, request: Request) -> Response:
        if not isinstance(request.data, dict):
            return Response(status=status.HTTP_400_BAD_REQUEST)
        client = request.data.get("client")
        digest = request.data.get("digest")
        if client not in ("Cursor", "Codex") or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            return Response(status=status.HTTP_400_BAD_REQUEST)

        # The unique token column atomically consumes the fingerprint, including
        # across simultaneous approvals. Never accept the fingerprint as a key.
        try:
            with transaction.atomic():
                device = APIToken.objects.create(
                    user=request.user,
                    user_type=int(request.user.is_bot),
                    label=f"{client} · {digest[:8]}",
                    token="ycx_digest_" + digest,
                    expired_at=timezone.now() + timedelta(days=30),
                )
        except IntegrityError:
            return Response(status=status.HTTP_409_CONFLICT)
        return Response(APITokenReadSerializer(device).data, status=status.HTTP_201_CREATED)
