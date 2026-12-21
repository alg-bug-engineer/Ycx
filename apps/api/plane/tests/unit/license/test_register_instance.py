# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Unit tests for the instance version reported by register_instance."""

import json

import pytest

from plane.license.management.commands.register_instance import Command


@pytest.mark.unit
@pytest.mark.parametrize(
    ("app_version", "expected"),
    [
        ("v1.5.2", "1.5.2"),
        ("v1.5.2-rc1", "1.5.2-rc1"),
        ("1.5.2", "1.5.2"),
        ("vnext", "vnext"),
    ],
)
def test_current_version_comes_from_app_version(monkeypatch, app_version, expected):
    monkeypatch.setenv("APP_VERSION", app_version)
    assert Command().check_for_current_version() == expected


@pytest.mark.unit
@pytest.mark.parametrize("app_version", [None, "", "  "])
def test_current_version_is_empty_without_app_version(monkeypatch, tmp_path, app_version):
    if app_version is None:
        monkeypatch.delenv("APP_VERSION", raising=False)
    else:
        monkeypatch.setenv("APP_VERSION", app_version)
    # A package.json in the working directory must not be used as the version.
    (tmp_path / "package.json").write_text(json.dumps({"version": "9.8.7"}))
    monkeypatch.chdir(tmp_path)
    assert Command().check_for_current_version() == ""


@pytest.mark.unit
@pytest.mark.parametrize("existing_name", [None, "Plane Community Edition", "Custom"])
def test_local_registration_disables_telemetry(monkeypatch, existing_name):
    from unittest.mock import Mock

    from plane.license.management.commands import register_instance

    manager = Mock()
    existing = Mock(instance_name=existing_name, is_telemetry_enabled=True) if existing_name else None
    manager.first.return_value = existing
    monkeypatch.setattr(register_instance, "Instance", Mock(objects=manager))
    monkeypatch.setenv("APP_VERSION", "v1.5.2")
    Command().handle(machine_signature="test")

    if existing is None:
        values = manager.create.call_args.kwargs
        assert values["instance_name"] == "Ycx"
        assert values["is_telemetry_enabled"] is False
        assert values["latest_version"] == "1.5.2"
    else:
        assert existing.instance_name == ("Custom" if existing_name == "Custom" else "Ycx")
        assert existing.is_telemetry_enabled is False
        assert existing.latest_version == "1.5.2"
        existing.save.assert_called_once()
