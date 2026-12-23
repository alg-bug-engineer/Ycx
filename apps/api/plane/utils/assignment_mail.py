# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import json

from plane.license.models import InstanceConfiguration
from plane.utils.instance_config_variables.core import ASSIGNMENT_DEFAULTS


def project_mail_key(project_id):
    return f"PROJECT_MAIL_{project_id}"


def assignment_config(project_id=None):
    config = ASSIGNMENT_DEFAULTS.copy()
    keys = [*config]
    if project_id:
        keys.append(project_mail_key(project_id))
    rows = dict(InstanceConfiguration.objects.filter(key__in=keys).values_list("key", "value"))
    override = rows.pop(project_mail_key(project_id), None)
    config.update(rows)
    if override:
        config.update(json.loads(override))
    return config
