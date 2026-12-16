"""NSIS installer/uninstaller settings-preservation pins (#767)."""

from __future__ import annotations

import re
from pathlib import Path

from open_garden_planner.app.settings import (
    PRODUCTION_APPLICATION_NAME,
    PRODUCTION_ORGANIZATION_NAME,
)

ROOT = Path(__file__).resolve().parents[2]
NSI = (ROOT / "installer" / "ogp_installer.nsi").read_text(encoding="utf-8")


def _code_lines() -> list[str]:
    """Installer instructions with ``;`` comment-only lines and inline comments removed."""
    lines = []
    for raw in NSI.splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        lines.append(line)
    return lines


def _uninstall_section() -> str:
    start = NSI.index('Section "Uninstall"')
    end = NSI.index("SectionEnd", start)
    lines = []
    for raw in NSI[start:end].splitlines():
        code = raw.split(";", 1)[0].strip()
        if code:
            lines.append(code)
    return "\n".join(lines)


def test_the_installer_never_deletes_the_hkcu_settings_key() -> None:
    """QSettings lives in HKCU\\Software\\cofade\\Open Garden Planner.

    An NSIS update silently runs the old uninstaller; it must leave the HKCU settings
    key alone so preferences survive every release (#767).
    """
    settings_key = (
        f"Software\\{PRODUCTION_ORGANIZATION_NAME}\\{PRODUCTION_APPLICATION_NAME}"
    ).lower()
    delete_lines = [line for line in _code_lines() if line.lower().startswith("deleteregkey")]
    assert delete_lines, "the uninstaller deletes its own registration keys"
    for line in delete_lines:
        lowered = line.lower()
        assert "hkcu" not in lowered and "hkey_current_user" not in lowered, line
        assert settings_key not in lowered, line
        # The only deleted registry roots are the file association (HKCR) and its own
        # uninstall entry under HKLM.
        assert re.match(r"deleteregkey\s+(hkcr|hklm)\b", lowered), line


def test_the_uninstaller_deletes_only_the_install_tree_shortcuts_association_and_uninstall_key() -> None:
    section = _uninstall_section()
    assert "RMDir /r \"$INSTDIR\"" in section
    assert "DeleteRegKey HKCR \".ogp\"" in section
    assert "DeleteRegKey HKCR \"OpenGardenPlanner.Project\"" in section
    assert 'DeleteRegKey HKLM "${UNINSTALL_REG_KEY}"' in section
    lowered = section.lower()
    assert "hkcu" not in lowered and "hkey_current_user" not in lowered
    assert "appdata" not in lowered
    assert "localappdata" not in lowered
    # User documents/plans and the library under Documents are never deleted.
    assert "rmdir" not in lowered.replace("rmdir /r \"$instdir\"", "").replace(
        "rmdir /r \"$smprograms\\${app_name}\"", ""
    )


def test_an_update_runs_the_old_uninstaller_silently_before_installing() -> None:
    """The update path is the silent uninstall in .onInit; with no HKCU delete above,
    the settings survive the upgrade and are only touched by the app itself."""
    init_start = NSI.index("Function .onInit")
    init_end = NSI.index("FunctionEnd", init_start)
    on_init = NSI[init_start:init_end]
    assert "ExecWait '$R0 /S _?=$INSTDIR'" in on_init
    assert on_init.index("ExecWait '$R0 /S _?=$INSTDIR'") < init_end
