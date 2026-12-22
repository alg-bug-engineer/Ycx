# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.urls import Resolver404, resolve


class RequestBodySizeLimitMiddleware:
    """
    Middleware to catch RequestDataTooBig exceptions and return
    413 Request Entity Too Large instead of 400 Bad Request.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if (
            request.method == "POST"
            and request.content_type == "multipart/form-data"
            and request.path_info.endswith("/wiki-files/")
        ):
            try:
                if resolve(request.path_info).url_name == "wiki-files":
                    length = request.META.get("CONTENT_LENGTH", "")
                    if not length.isdecimal() or int(length) > 101 * 1024 * 1024:
                        return JsonResponse({"error": "单次上传最大 100 MB。"}, status=413)
                    request.wiki_upload = True
                    return self.get_response(request)
            except Resolver404:
                pass
        try:
            _ = request.body
        except RequestDataTooBig:
            return JsonResponse(
                {
                    "error": "REQUEST_BODY_TOO_LARGE",
                    "detail": "The size of the request body exceeds the maximum allowed size.",
                },
                status=413,
            )

        # If body size is OK, continue with the request
        return self.get_response(request)
