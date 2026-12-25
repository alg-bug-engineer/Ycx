# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from .base import BaseSerializer
from plane.license.models import InstanceConfiguration
from plane.license.utils.encryption import decrypt_data
from plane.utils.llm import KEY_MASK


class InstanceConfigurationSerializer(BaseSerializer):
    class Meta:
        model = InstanceConfiguration
        fields = "__all__"

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # The admin form can retain or replace the LLM key without ever reading it.
        if instance.key == "LLM_API_KEY":
            data["value"] = KEY_MASK if instance.value else ""
        elif instance.is_encrypted and instance.value is not None:
            data["value"] = decrypt_data(instance.value)

        return data
