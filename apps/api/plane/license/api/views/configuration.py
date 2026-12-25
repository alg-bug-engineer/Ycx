# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Python imports
from smtplib import (
    SMTPAuthenticationError,
    SMTPConnectError,
    SMTPRecipientsRefused,
    SMTPSenderRefused,
    SMTPServerDisconnected,
)

# Django imports
from django.conf import settings
from django.core.mail import BadHeaderError, EmailMultiAlternatives, get_connection
from django.db import transaction
from django.db.models import Q, Case, When, Value

# Third party imports
from rest_framework import status
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError

# Module imports
from .base import BaseAPIView
from plane.license.api.permissions import InstanceAdminPermission
from plane.license.models import InstanceConfiguration
from plane.license.api.serializers import InstanceConfigurationSerializer
from plane.license.utils.encryption import encrypt_data
from plane.utils.cache import invalidate_cache
from plane.utils.instance_config_variables.core import llm_config_variables
from plane.utils.llm import KEY_MASK, GatewayError, gateway, get_llm_config, normalize_base_url
from plane.license.utils.instance_value import get_email_configuration


PROJECT_SETTINGS = ("PROJECT_MAIL", "PROJECT_REMINDERS", "PROJECT_DAILY_REPORTS")


def validate_ai_settings(data):
    limits = {"LLM_API_KEY": 4096, "LLM_BASE_URL": 2048, "LLM_MODEL": 256, "LLM_PROVIDER": 64}
    if not limits.keys() & data.keys():
        return
    if not settings.SKIP_ENV_VAR:
        raise ValidationError({"error": "当前实例由环境变量管理 AI 设置，请联系部署管理员。"})
    for key in limits.keys() & data.keys():
        value = data[key]
        if not isinstance(value, str) or not value.isprintable() or len(value) > limits[key]:
            raise ValidationError({"error": "请填写有效的 AI 设置。"})
        data[key] = value.strip()

    if "LLM_API_KEY" in data:
        key = data["LLM_API_KEY"]
        if key == KEY_MASK or not key.isascii() or " " in key:
            raise ValidationError({"error": "请填写有效的接口密钥。"})
    if "LLM_BASE_URL" in data:
        try:
            data["LLM_BASE_URL"] = normalize_base_url(data["LLM_BASE_URL"])
        except ValueError:
            raise ValidationError({"error": "请输入有效的 HTTPS 接口根地址，不含密钥、参数或 /chat/completions。"})

    # Serialize concurrent edits across the URL and its credential. Older
    # installations may not have run configure_instance for the new URL yet.
    current = {}
    for item in llm_config_variables:
        if item["key"] not in limits:
            continue
        defaults = item.copy()
        name = defaults.pop("key")
        if defaults["is_encrypted"]:
            defaults["value"] = encrypt_data(defaults["value"])
        row, _ = InstanceConfiguration.objects.select_for_update().get_or_create(key=name, defaults=defaults)
        current[name] = row.value
    if (
        "LLM_BASE_URL" in data
        and data["LLM_BASE_URL"] != (current["LLM_BASE_URL"] or "").rstrip("/")
        and current["LLM_API_KEY"]
        and "LLM_API_KEY" not in data
    ):
        raise ValidationError({"error": "更换接口地址时，请重新输入对应的密钥或先清除原密钥。"})


class InstanceConfigurationEndpoint(BaseAPIView):
    permission_classes = [InstanceAdminPermission]

    def get(self, request):
        instance_configurations = InstanceConfiguration.objects.exclude(category__in=PROJECT_SETTINGS)
        serializer = InstanceConfigurationSerializer(instance_configurations, many=True)
        return Response(serializer.data, headers={"Cache-Control": "private, no-store"})

    @invalidate_cache(path="/api/instances/configurations/", user=False)
    @invalidate_cache(path="/api/instances/", user=False)
    @transaction.atomic
    def patch(self, request):
        if not isinstance(request.data, dict):
            raise ValidationError({"error": "请提交有效的配置对象。"})
        for key, limit in (("CARD_MAIL_SUBJECT", 200), ("CARD_MAIL_BODY", 5000)):
            if key in request.data:
                text = request.data[key]
                if not isinstance(text, str) or not text.strip() or len(text) > limit:
                    return Response({"error": "请填写有效的邮件模板"}, status=status.HTTP_400_BAD_REQUEST)
                if key == "CARD_MAIL_SUBJECT" and ("\n" in text or "\r" in text):
                    return Response({"error": "标题不能换行"}, status=status.HTTP_400_BAD_REQUEST)
        data = request.data.copy()
        validate_ai_settings(data)
        configurations = InstanceConfiguration.objects.filter(key__in=data.keys()).exclude(
            category__in=PROJECT_SETTINGS
        )

        bulk_configurations = []
        for configuration in configurations:
            raw_value = data.get(configuration.key, configuration.value)
            value = "" if raw_value is None else str(raw_value).strip()
            if configuration.key == "LLM_API_KEY":
                configuration.is_encrypted = True
            if configuration.is_encrypted:
                configuration.value = encrypt_data(value)
                if configuration.key == "LLM_API_KEY" and value and not configuration.value:
                    raise ValidationError({"error": "密钥加密失败，请检查服务配置。"})
            else:
                configuration.value = value
            bulk_configurations.append(configuration)

        InstanceConfiguration.objects.bulk_update(bulk_configurations, ["value", "is_encrypted"], batch_size=100)

        serializer = InstanceConfigurationSerializer(configurations, many=True)
        return Response(serializer.data, headers={"Cache-Control": "private, no-store"})


class AICredentialCheckEndpoint(BaseAPIView):
    permission_classes = [InstanceAdminPermission]

    def post(self, request):
        # Only test the saved configuration. Never pair a request-supplied
        # address or prompt with the instance credential.
        config = get_llm_config()
        if not config or config.provider != "openai":
            return Response({"error": "请先保存接口设置并配置对应的密钥。"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            if isinstance(request.data, dict) and request.data.get("list_models") is True:
                return Response({"models": gateway(config)})
            gateway(config, {"model": config.model, "messages": [{"role": "user", "content": "Reply only with OK."}]})
        except GatewayError as exc:
            return Response({"error": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        return Response(status=status.HTTP_204_NO_CONTENT)


class DisableEmailFeatureEndpoint(BaseAPIView):
    permission_classes = [InstanceAdminPermission]

    @invalidate_cache(path="/api/instances/", user=False)
    def delete(self, request):
        try:
            InstanceConfiguration.objects.filter(
                Q(
                    key__in=[
                        "EMAIL_HOST",
                        "EMAIL_HOST_USER",
                        "EMAIL_HOST_PASSWORD",
                        "ENABLE_SMTP",
                        "EMAIL_PORT",
                        "EMAIL_FROM",
                    ]
                )
            ).update(value=Case(When(key="ENABLE_SMTP", then=Value("0")), default=Value("")))
            return Response(status=status.HTTP_200_OK)
        except Exception:
            return Response(
                {"error": "Failed to disable email configuration"},
                status=status.HTTP_400_BAD_REQUEST,
            )


class EmailCredentialCheckEndpoint(BaseAPIView):
    def post(self, request):
        receiver_email = request.data.get("receiver_email", False)
        if not receiver_email:
            return Response(
                {"error": "Receiver email is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        (
            EMAIL_HOST,
            EMAIL_HOST_USER,
            EMAIL_HOST_PASSWORD,
            EMAIL_PORT,
            EMAIL_USE_TLS,
            EMAIL_USE_SSL,
            EMAIL_FROM,
        ) = get_email_configuration()

        # Configure all the connections
        connection = get_connection(
            host=EMAIL_HOST,
            port=int(EMAIL_PORT),
            username=EMAIL_HOST_USER,
            password=EMAIL_HOST_PASSWORD,
            use_tls=EMAIL_USE_TLS == "1",
            use_ssl=EMAIL_USE_SSL == "1",
        )
        # Prepare email details
        subject = "Email Notification from Plane"
        message = "This is a sample email notification sent from Plane application."
        # Send the email
        try:
            msg = EmailMultiAlternatives(
                subject=subject,
                body=message,
                from_email=EMAIL_FROM,
                to=[receiver_email],
                connection=connection,
            )
            msg.send(fail_silently=False)
            return Response({"message": "Email successfully sent."}, status=status.HTTP_200_OK)
        except BadHeaderError:
            return Response({"error": "Invalid email header."}, status=status.HTTP_400_BAD_REQUEST)
        except SMTPAuthenticationError:
            return Response(
                {"error": "Invalid credentials provided"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except SMTPConnectError:
            return Response(
                {"error": "Could not connect with the SMTP server."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except SMTPSenderRefused:
            return Response(
                {"error": "From address is invalid."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except SMTPServerDisconnected:
            return Response(
                {"error": "SMTP server disconnected unexpectedly."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except SMTPRecipientsRefused:
            return Response(
                {"error": "All recipient addresses were refused."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except TimeoutError:
            return Response(
                {"error": "Timeout error while trying to connect to the SMTP server."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except ConnectionError:
            return Response(
                {"error": "Network connection error. Please check your internet connection."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except Exception:
            return Response(
                {"error": "Could not send email. Please check your configuration"},
                status=status.HTTP_400_BAD_REQUEST,
            )
