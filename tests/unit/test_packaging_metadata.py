"""Packaging metadata: PEP 639 license terms and the frozen version artifact.

#574 fixed the license table; #596 fixed the stale ``_version.py`` that made a
direct PyInstaller build's About report 1.2.0. Both are properties of the
built artifact, so they are pinned here next to the spec that ships them.

setuptools 82/84 warns that ``project.license = {text = ...}`` and the
``License ::`` classifier are deprecated (due 2027-02-18), and an isolated build
(``[build-system] requires`` floats) picks up the newest setuptools regardless of
the build group's pin. The manifest is therefore an SPDX expression plus
``license-files``, and the build floor is high enough to understand it.
"""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from pathlib import Path

import pytest
from installer.openssl_pin import pin_openssl_pair

import open_garden_planner

ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


@pytest.mark.guard
def test_the_generated_version_module_is_a_build_artifact() -> None:
    """The stale tracked `_version.py` 1.2.0 made a direct PyInstaller About say 1.2.0.

    `build_installer.py` writes the module for a release; a direct PyInstaller
    build has none, so the frozen app falls back to `__version__`.
    """
    assert open_garden_planner.__version__ == PYPROJECT["project"]["version"]
    assert "src/open_garden_planner/_version.py" in (ROOT / ".gitignore").read_text(
        encoding="utf-8"
    )
    from open_garden_planner.services.update_checker import get_current_version

    assert get_current_version() == open_garden_planner.__version__


def test_the_frozen_version_falls_back_without_the_generated_module(monkeypatch) -> None:
    from open_garden_planner.services.update_checker import get_current_version

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setitem(sys.modules, "open_garden_planner._version", None)
    assert get_current_version() == open_garden_planner.__version__


@pytest.mark.guard
def test_the_frozen_release_reads_the_version_module_it_wrote(monkeypatch) -> None:
    """The release path still wins: ``build_installer.py`` writes the release version.

    It may lead ``pyproject.toml`` until the automatic version-sync PR, so a
    frozen release build must report the module, not ``__version__``.
    """
    from types import ModuleType

    from open_garden_planner.services.update_checker import get_current_version

    module = ModuleType("open_garden_planner._version")
    module.__version__ = "9.9.9"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setitem(sys.modules, "open_garden_planner._version", module)
    assert get_current_version() == "9.9.9"


@pytest.mark.guard
def test_the_frozen_spec_bundles_a_generated_version_module() -> None:
    """PyInstaller sees only STATIC imports; the dynamic read needs the spec to list it.

    `build_installer.py` writes `_version.py` before PyInstaller runs, and a
    release build must therefore add it as a hidden import when it exists. A
    direct build has no file, so the entry is conditional.
    """
    spec = (ROOT / "installer" / "ogp.spec").read_text(encoding="utf-8")
    assert 'GENERATED_VERSION_MODULE = SRC / "open_garden_planner" / "_version.py"' in spec
    assert re.search(
        r'\[\s*"open_garden_planner\._version"\s*\]\s*if GENERATED_VERSION_MODULE\.exists\(\)',
        spec,
    ), "a release build must bundle the dynamically imported version module"


def test_the_build_writes_then_removes_the_generated_version_module(tmp_path, monkeypatch) -> None:
    """The file is written for exactly one PyInstaller run (PF-CI-15).

    If a release build left it behind, a later direct build would bundle the
    release version and report it in About.
    """
    from installer import build_installer

    monkeypatch.setattr(build_installer, "ROOT", tmp_path)
    written = build_installer._write_version_module("9.9.9")
    assert written == tmp_path / "src" / "open_garden_planner" / "_version.py"
    assert '__version__ = "9.9.9"' in written.read_text(encoding="utf-8")

    build_installer._remove_version_module()
    assert not written.exists()


@pytest.mark.guard
def test_license_is_an_spdx_expression() -> None:
    project = PYPROJECT["project"]
    assert project["license"] == "GPL-3.0-or-later"
    assert project["license-files"] == ["LICENSE"]
    assert not [c for c in project["classifiers"] if c.startswith("License ::")], (
        "a License :: classifier is deprecated when an SPDX license expression is present"
    )


def test_the_license_file_is_shipped() -> None:
    text = (ROOT / "LICENSE").read_text(encoding="utf-8", errors="replace")
    assert "GNU GENERAL PUBLIC LICENSE" in text


@pytest.mark.guard
def test_the_build_floor_supports_pep_639() -> None:
    """PEP 639 support arrived in setuptools 77; an isolated build must not fall below it."""
    requires = PYPROJECT["build-system"]["requires"]
    floors = [
        tuple(int(part) for part in raw.split(">=", 1)[1].split("."))
        for raw in requires
        if raw.startswith("setuptools>=")
    ]
    assert floors, requires
    assert floors[0] >= (77,), requires


SPEC = ROOT / "installer" / "ogp.spec"
HELPER = "pin_openssl_pair"


def _is_name_call(node: ast.AST, name: str) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == name
    )


def check_openssl_pin_call_site(source: str) -> None:
    """Assert the spec assigns the helper's result to `a.binaries` between Analysis and COLLECT."""
    tree = ast.parse(source)
    imported = any(
        isinstance(n, ast.ImportFrom)
        and n.module == "openssl_pin"
        and any(alias.name == HELPER and alias.asname is None for alias in n.names)
        for n in tree.body
    )
    assert imported, f"the spec does not import {HELPER} from openssl_pin"
    analysis = [
        n.lineno
        for n in tree.body
        if isinstance(n, ast.Assign)
        and [t.id for t in n.targets if isinstance(t, ast.Name)] == ["a"]
        and _is_name_call(n.value, "Analysis")
    ]
    assert len(analysis) == 1, "expected exactly one top-level `a = Analysis(...)`"
    collects = [n.lineno for n in ast.walk(tree) if _is_name_call(n, "COLLECT")]
    assert collects, "the spec has no COLLECT(...) call"
    pins = [
        n.lineno
        for n in tree.body
        if isinstance(n, ast.Assign)
        and len(n.targets) == 1
        and isinstance(n.targets[0], ast.Attribute)
        and isinstance(n.targets[0].value, ast.Name)
        and n.targets[0].value.id == "a"
        and n.targets[0].attr == "binaries"
        and _is_name_call(n.value, HELPER)
    ]
    assert len(pins) == 1, f"expected exactly one top-level `a.binaries = {HELPER}(...)`"
    assert analysis[0] < pins[0] < min(collects), (
        "the pin must come after `a = Analysis(` and before the first COLLECT("
    )


PIN_LINE = "a.binaries = pin_openssl_pair(list(a.binaries))\n"


@pytest.mark.guard
def test_the_spec_pins_the_openssl_pair_at_the_right_place() -> None:
    """PF-CI-22: the build must assign the helper's result to `a.binaries` before COLLECT."""
    check_openssl_pin_call_site(SPEC.read_text(encoding="utf-8"))


@pytest.mark.parametrize("mutant", ["deleted", "after_collect", "result_discarded"])
def test_the_call_site_check_fails_for_a_broken_spec(mutant: str) -> None:
    source = SPEC.read_text(encoding="utf-8")
    assert source.count(PIN_LINE) == 1
    if mutant == "deleted":
        broken = source.replace(PIN_LINE, "")
    elif mutant == "after_collect":
        broken = source.replace(PIN_LINE, "") + "\n" + PIN_LINE
    else:
        broken = source.replace(PIN_LINE, "pin_openssl_pair(list(a.binaries))\n")
    assert broken != source
    with pytest.raises(AssertionError):
        check_openssl_pin_call_site(broken)


def _openssl_toc(tmp_path: Path, names: tuple[str, ...]) -> tuple[list, Path, Path]:
    dlls = tmp_path / "DLLs"
    stray = tmp_path / "git" / "mingw64" / "bin"
    dlls.mkdir()
    stray.mkdir(parents=True)
    for name in names:
        (dlls / name).write_bytes(b"")
        (stray / name).write_bytes(b"")
    toc = [("_ssl.pyd", str(dlls / "_ssl.pyd"), "EXTENSION")]
    toc += [(name, str(stray / name), "BINARY") for name in names]
    return toc, dlls, stray


@pytest.mark.parametrize(
    "names",
    [
        ("libssl-3-x64.dll", "libcrypto-3-x64.dll"),
        ("libssl-3.dll", "libcrypto-3.dll"),
    ],
)
def test_the_pin_replaces_a_stray_pair_with_the_pair_beside_ssl(
    tmp_path: Path, names: tuple[str, ...]
) -> None:
    toc, dlls, _stray = _openssl_toc(tmp_path, names)
    result = pin_openssl_pair(toc)
    pair = {dest: Path(src).parent for dest, src, _ in result if dest.startswith("lib")}
    assert pair == dict.fromkeys(names, dlls)
    assert [dest for dest, *_ in result].count(names[0]) == 1


def test_the_pin_leaves_a_toc_without_the_ssl_extension_unchanged(tmp_path: Path) -> None:
    toc = [("libssl-3.dll", str(tmp_path / "libssl-3.dll"), "BINARY")]
    assert pin_openssl_pair(toc) == toc


def test_the_pin_stops_when_nothing_sits_beside_the_ssl_extension(tmp_path: Path) -> None:
    toc = [("_ssl.pyd", str(tmp_path / "_ssl.pyd"), "EXTENSION")]
    with pytest.raises(SystemExit):
        pin_openssl_pair(toc)


@pytest.mark.parametrize("present", ["libssl-3.dll", "libcrypto-3.dll"])
def test_the_pin_refuses_a_half_pair(tmp_path: Path, present: str) -> None:
    toc, _dlls, _stray = _openssl_toc(tmp_path, ("libssl-3.dll", "libcrypto-3.dll"))
    (tmp_path / "DLLs" / ("libcrypto-3.dll" if present == "libssl-3.dll" else "libssl-3.dll")).unlink()
    with pytest.raises(SystemExit):
        pin_openssl_pair(toc)


def test_the_pin_keeps_a_vendored_copy_in_a_subfolder(tmp_path: Path) -> None:
    toc, dlls, _stray = _openssl_toc(tmp_path, ("libssl-3.dll", "libcrypto-3.dll"))
    vendored = ("somepkg/libcrypto-3.dll", str(tmp_path / "vendor.dll"), "BINARY")
    result = pin_openssl_pair([*toc, vendored])
    assert vendored in result
    assert [d for d, *_ in result].count("libcrypto-3.dll") == 1


def test_the_pin_keeps_the_original_case_of_the_file_name(tmp_path: Path) -> None:
    toc, dlls, _stray = _openssl_toc(tmp_path, ("LibSSL-3.dll", "LibCrypto-3.dll"))
    toc.append(("libssl-3.dll", str(tmp_path / "x.dll"), "BINARY"))
    result = pin_openssl_pair(toc)
    dests = {dest for dest, *_ in result if dest.lower().startswith("lib")}
    assert dests == {"LibSSL-3.dll", "LibCrypto-3.dll"}
    assert all(Path(src).parent == dlls for dest, src, _ in result if dest in dests)
