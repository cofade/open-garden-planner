"""Unit tests for the installed-package update probe (#767)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from open_garden_planner import main as main_module
from open_garden_planner.app.settings import create_qsettings
from open_garden_planner.models import storage_paths


def test_the_probe_is_a_noop_without_its_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(main_module.SELFTEST_PROBE_WRITE_ENV, raising=False)
    monkeypatch.delenv(main_module.SELFTEST_PROBE_VERIFY_ENV, raising=False)

    def forbidden() -> Any:
        raise AssertionError("an ordinary --selftest must not touch settings")

    monkeypatch.setattr(
        "open_garden_planner.app.settings.create_qsettings", forbidden
    )
    assert main_module._selftest_install_probe() is True


def test_the_probe_writes_and_verifies_a_setting_and_library_packet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(storage_paths, "get_library_dir", lambda: tmp_path / "Library")
    settings = create_qsettings()
    settings.remove(main_module.SELFTEST_PROBE_SETTINGS_KEY)
    settings.sync()
    try:
        monkeypatch.setenv(main_module.SELFTEST_PROBE_WRITE_ENV, "probe-v1")
        monkeypatch.delenv(main_module.SELFTEST_PROBE_VERIFY_ENV, raising=False)
        assert main_module._selftest_install_probe() is True
        assert settings.value(main_module.SELFTEST_PROBE_SETTINGS_KEY) == "probe-v1"
        library_file = tmp_path / "Library" / "seed_inventory.json"
        assert library_file.is_file()
        import json

        saved = json.loads(library_file.read_text(encoding="utf-8"))
        assert any(
            item["id"] == main_module.SELFTEST_PROBE_PACKET_ID
            and item["species_name"] == "probe-v1"
            for item in saved
        )

        # A fresh process verifies the same values after the update.
        monkeypatch.delenv(main_module.SELFTEST_PROBE_WRITE_ENV)
        monkeypatch.setenv(main_module.SELFTEST_PROBE_VERIFY_ENV, "probe-v1")
        assert main_module._selftest_install_probe() is True

        # The verification fails if either the setting or the library entry is lost.
        monkeypatch.setenv(main_module.SELFTEST_PROBE_VERIFY_ENV, "probe-v2")
        assert main_module._selftest_install_probe() is False
        monkeypatch.setenv(main_module.SELFTEST_PROBE_VERIFY_ENV, "probe-v1")
        library_file.unlink()
        assert main_module._selftest_install_probe() is False
    finally:
        settings.remove(main_module.SELFTEST_PROBE_SETTINGS_KEY)
        settings.sync()
