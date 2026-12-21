# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.


from celery import shared_task


@shared_task
def push_instance_metrics():
    """Discard pending telemetry tasks queued before the Ycx upgrade."""
    return None
