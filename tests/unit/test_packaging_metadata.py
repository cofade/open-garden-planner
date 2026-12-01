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
import struct
import sys
import tomllib
from pathlib import Path

import pytest
from installer.openssl_pin import pe_imported_dlls, pin_openssl_pair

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


_MUTATING_LIST_METHODS = frozenset(
    {"append", "clear", "extend", "insert", "pop", "remove", "reverse", "sort"}
)


def _is_name_call(node: ast.AST, name: str) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == name
    )


def _is_attr_of_any(node: ast.AST, roots: set[str], attr: str) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in roots
        and node.attr == attr
    )


def _is_a_binaries(node: ast.AST) -> bool:
    return _is_attr_of_any(node, {"a"}, "binaries")


def _is_binaries_input(node: ast.AST) -> bool:
    if _is_a_binaries(node):
        return True
    return (
        _is_name_call(node, "list")
        and isinstance(node, ast.Call)
        and len(node.args) == 1
        and not node.keywords
        and _is_a_binaries(node.args[0])
    )


def _targets_tracked(
    target: ast.AST, a_aliases: set[str], bin_aliases: set[str]
) -> bool:
    if isinstance(target, ast.Name):
        return target.id in a_aliases or target.id in bin_aliases
    if _is_attr_of_any(target, a_aliases, "binaries"):
        return True
    if isinstance(target, ast.Subscript):
        return _is_attr_of_any(target.value, a_aliases, "binaries") or (
            isinstance(target.value, ast.Name) and target.value.id in bin_aliases
        )
    if isinstance(target, (ast.Tuple, ast.List)):
        return any(_targets_tracked(elt, a_aliases, bin_aliases) for elt in target.elts)
    if isinstance(target, ast.Starred):
        return _targets_tracked(target.value, a_aliases, bin_aliases)
    return False


def _child_stmt_blocks(stmt: ast.AST) -> list[list[ast.stmt]]:
    blocks: list[list[ast.stmt]] = []
    for field in ("body", "orelse", "finalbody"):
        child = getattr(stmt, field, None)
        if isinstance(child, list) and child:
            blocks.append(child)
    handlers = getattr(stmt, "handlers", None)
    if isinstance(handlers, list):
        for handler in handlers:
            if handler.body:
                blocks.append(handler.body)
    cases = getattr(stmt, "cases", None)
    if isinstance(cases, list):
        for case in cases:
            if case.body:
                blocks.append(case.body)
    return blocks


def _record_alias_binding(
    target: ast.AST, rhs: ast.AST, a_aliases: set[str], bin_aliases: set[str]
) -> None:
    if not isinstance(target, ast.Name):
        return
    if isinstance(rhs, ast.Name) and rhs.id in a_aliases:
        a_aliases.add(target.id)
    elif _is_attr_of_any(rhs, a_aliases, "binaries") or (
        isinstance(rhs, ast.Name) and rhs.id in bin_aliases
    ):
        bin_aliases.add(target.id)


def _record_aliases_shallow(
    stmt: ast.AST, a_aliases: set[str], bin_aliases: set[str]
) -> None:
    """Track simple aliases like ``b = a``, ``bins = a.binaries``, or annotated/walrus forms."""
    if isinstance(stmt, ast.Assign):
        for t in stmt.targets:
            _record_alias_binding(t, stmt.value, a_aliases, bin_aliases)
    elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
        _record_alias_binding(stmt.target, stmt.value, a_aliases, bin_aliases)
    for node in _exprs_of_stmt(stmt):
        if isinstance(node, ast.NamedExpr):
            _record_alias_binding(node.target, node.value, a_aliases, bin_aliases)


def _node_mutates_tracked(
    node: ast.AST, a_aliases: set[str], bin_aliases: set[str]
) -> bool:
    if isinstance(node, ast.Assign):
        return any(_targets_tracked(t, a_aliases, bin_aliases) for t in node.targets)
    if isinstance(node, (ast.AugAssign, ast.AnnAssign, ast.NamedExpr)):
        return _targets_tracked(node.target, a_aliases, bin_aliases)
    if isinstance(node, ast.Delete):
        return any(_targets_tracked(t, a_aliases, bin_aliases) for t in node.targets)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"setattr", "delattr"}
        and node.args
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id in a_aliases
    ):
        return True
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in _MUTATING_LIST_METHODS
        and (
            _is_attr_of_any(node.func.value, a_aliases, "binaries")
            or (
                isinstance(node.func.value, ast.Name)
                and node.func.value.id in bin_aliases
            )
        )
    )


def _exprs_of_stmt(stmt: ast.AST) -> list[ast.AST]:
    """Return AST nodes owned directly by ``stmt`` (excluding nested statement blocks)."""
    child_stmts: set[int] = {id(s) for block in _child_stmt_blocks(stmt) for s in block}
    nodes: list[ast.AST] = []
    stack: list[ast.AST] = [stmt]
    while stack:
        cur = stack.pop()
        if cur is not stmt and id(cur) in child_stmts:
            continue
        nodes.append(cur)
        stack.extend(ast.iter_child_nodes(cur))
    return nodes


def _check_stmt_for_tracked_mutation(
    stmt: ast.AST, a_aliases: set[str], bin_aliases: set[str]
) -> bool:
    """Return True if ``stmt`` (or any nested block, tracking aliases in order) mutates tracked."""
    for node in _exprs_of_stmt(stmt):
        if _node_mutates_tracked(node, a_aliases, bin_aliases):
            return True
    _record_aliases_shallow(stmt, a_aliases, bin_aliases)
    for block in _child_stmt_blocks(stmt):
        for child in block:
            if _check_stmt_for_tracked_mutation(child, a_aliases, bin_aliases):
                return True
    return False


def _expected_collect_args(call: ast.Call) -> bool:
    """Verify COLLECT receives exactly ``(exe, a.binaries, a.zipfiles, a.datas)``."""
    if len(call.args) != 4:
        return False
    exe_arg, bin_arg, zip_arg, data_arg = call.args
    return (
        isinstance(exe_arg, ast.Name)
        and exe_arg.id == "exe"
        and _is_a_binaries(bin_arg)
        and _is_attr_of_any(zip_arg, {"a"}, "zipfiles")
        and _is_attr_of_any(data_arg, {"a"}, "datas")
    )


def check_openssl_pin_call_site(source: str) -> None:
    """Assert `a.binaries` flows from Analysis into the helper and unaltered into COLLECT."""
    tree = ast.parse(source)
    imported = any(
        isinstance(n, ast.ImportFrom)
        and n.module == "openssl_pin"
        and any(alias.name == HELPER and alias.asname is None for alias in n.names)
        for n in tree.body
    )
    assert imported, f"the spec does not import {HELPER} from openssl_pin"
    analyses = [
        (idx, n)
        for idx, n in enumerate(tree.body)
        if isinstance(n, ast.Assign)
        and [t.id for t in n.targets if isinstance(t, ast.Name)] == ["a"]
        and _is_name_call(n.value, "Analysis")
    ]
    assert len(analyses) == 1, "expected exactly one top-level `a = Analysis(...)`"
    analysis_idx, analysis_stmt = analyses[0]

    collects = [n for n in ast.walk(tree) if _is_name_call(n, "COLLECT")]
    assert collects, "the spec has no COLLECT(...) call"
    for collect_call in collects:
        assert isinstance(collect_call, ast.Call)
        assert _expected_collect_args(collect_call), (
            "COLLECT(...) must receive `(exe, a.binaries, a.zipfiles, a.datas)`"
        )

    pins = [
        (idx, n)
        for idx, n in enumerate(tree.body)
        if isinstance(n, ast.Assign)
        and len(n.targets) == 1
        and _is_a_binaries(n.targets[0])
        and _is_name_call(n.value, HELPER)
    ]
    assert len(pins) == 1, f"expected exactly one top-level `a.binaries = {HELPER}(...)`"
    pin_idx, pin_stmt = pins[0]
    assert isinstance(pin_stmt.value, ast.Call)
    assert (
        len(pin_stmt.value.args) == 1
        and not pin_stmt.value.keywords
        and _is_binaries_input(pin_stmt.value.args[0])
    ), f"`{HELPER}` must be called with `a.binaries` or `list(a.binaries)`"

    first_collect_lineno = min(c.lineno for c in collects)
    last_collect_lineno = max(c.lineno for c in collects)
    assert analysis_stmt.lineno < pin_stmt.lineno < first_collect_lineno, (
        "the pin must come after `a = Analysis(` and before the first COLLECT("
    )

    a_aliases: set[str] = {"a"}
    bin_aliases: set[str] = set()
    for idx, stmt in enumerate(tree.body):
        if analysis_idx < idx < pin_idx:
            assert not _check_stmt_for_tracked_mutation(stmt, a_aliases, bin_aliases), (
                f"statement at line {stmt.lineno} mutates `a` or `a.binaries` before {HELPER}"
            )
        elif idx > pin_idx and stmt.lineno <= last_collect_lineno:
            assert not _check_stmt_for_tracked_mutation(stmt, a_aliases, bin_aliases), (
                f"statement at line {stmt.lineno} mutates `a` or `a.binaries` before COLLECT"
            )


PIN_LINE = "a.binaries = pin_openssl_pair(list(a.binaries))\n"


@pytest.mark.guard
def test_the_spec_pins_the_openssl_pair_at_the_right_place() -> None:
    """PF-CI-22: the build must assign the helper's result to `a.binaries` before COLLECT."""
    check_openssl_pin_call_site(SPEC.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "mutant",
    [
        "deleted",
        "after_collect",
        "result_discarded",
        "wrong_input",
        "restored_before_collect",
        "setattr_restored_before_collect",
        "alias_mutated_before_collect",
        "annotated_alias_mutated_before_collect",
        "nested_alias_mutated_before_collect",
        "collect_uses_other_binaries",
        "collect_extra_binaries_arg",
    ],
)
def test_the_call_site_check_fails_for_a_broken_spec(mutant: str) -> None:
    source = SPEC.read_text(encoding="utf-8")
    assert source.count(PIN_LINE) == 1
    if mutant == "deleted":
        broken = source.replace(PIN_LINE, "")
    elif mutant == "after_collect":
        broken = source.replace(PIN_LINE, "") + "\n" + PIN_LINE
    elif mutant == "result_discarded":
        broken = source.replace(PIN_LINE, "pin_openssl_pair(list(a.binaries))\n")
    elif mutant == "wrong_input":
        broken = source.replace(PIN_LINE, "a.binaries = pin_openssl_pair([])\n")
    elif mutant == "restored_before_collect":
        broken = source.replace(
            PIN_LINE,
            f"_orig_bins = list(a.binaries)\n{PIN_LINE}a.binaries = _orig_bins\n",
        )
    elif mutant == "setattr_restored_before_collect":
        broken = source.replace(
            PIN_LINE,
            f'_orig_bins = list(a.binaries)\n{PIN_LINE}setattr(a, "binaries", _orig_bins)\n',
        )
    elif mutant == "alias_mutated_before_collect":
        broken = source.replace(
            PIN_LINE,
            f"_orig_bins = list(a.binaries)\n{PIN_LINE}bins = a.binaries\nbins[:] = _orig_bins\n",
        )
    elif mutant == "annotated_alias_mutated_before_collect":
        broken = source.replace(
            PIN_LINE,
            f"_orig_bins = list(a.binaries)\n{PIN_LINE}bins: list = a.binaries\nbins[:] = _orig_bins\n",
        )
    elif mutant == "nested_alias_mutated_before_collect":
        broken = source.replace(
            PIN_LINE,
            f"_orig_bins = list(a.binaries)\n{PIN_LINE}if True:\n    bins = a.binaries\n    bins[:] = _orig_bins\n",
        )
    elif mutant == "collect_uses_other_binaries":
        broken = source.replace(
            "    a.binaries,\n",
            "    _orig_bins,\n",
            1,
        )
    else:
        broken = source.replace(
            "    a.binaries,\n",
            "    _orig_bins,\n    a.binaries,\n",
            1,
        )
    assert broken != source
    with pytest.raises(AssertionError):
        check_openssl_pin_call_site(broken)


def _minimal_pe_with_imports(dll_names: tuple[str, ...], *, pe32: bool = False) -> bytes:
    """Build a minimal valid PE32 or PE32+ image whose import directory lists ``dll_names``."""
    pe_off = 0x80
    opt_size = 0xE0 if pe32 else 0xF0  # standard optional header with 16 data directories
    sec_rva = 0x1000
    sec_raw_ptr = 0x200

    # Build .idata section: (len(dll_names) + 1) descriptors followed by NUL-terminated names.
    names_rel_off = (len(dll_names) + 1) * 20
    name_blobs = bytearray()
    descriptors = bytearray()
    for dll in dll_names:
        name_rva = sec_rva + names_rel_off + len(name_blobs)
        name_blobs.extend(dll.encode("ascii") + b"\x00")
        descriptors.extend(struct.pack("<IIIII", 0, 0, 0, name_rva, 0))
    descriptors.extend(b"\x00" * 20)
    idata = bytes(descriptors + name_blobs)
    raw_size = max(0x200, ((len(idata) + 0x1FF) // 0x200) * 0x200)
    idata_padded = idata.ljust(raw_size, b"\x00")

    image = bytearray(sec_raw_ptr)
    image[0:2] = b"MZ"
    struct.pack_into("<I", image, 0x3C, pe_off)
    image[pe_off : pe_off + 4] = b"PE\x00\x00"
    machine = 0x014C if pe32 else 0x8664
    struct.pack_into("<HHIIIHH", image, pe_off + 4, machine, 1, 0, 0, 0, opt_size, 0x2022)

    opt_off = pe_off + 24
    if pe32:
        struct.pack_into("<H", image, opt_off, 0x10B)  # PE32
        struct.pack_into("<I", image, opt_off + 92, 16)  # NumberOfRvaAndSizes
        struct.pack_into("<II", image, opt_off + 96 + 8, sec_rva, len(descriptors))
    else:
        struct.pack_into("<H", image, opt_off, 0x20B)  # PE32+
        struct.pack_into("<I", image, opt_off + 108, 16)  # NumberOfRvaAndSizes
        struct.pack_into("<II", image, opt_off + 112 + 8, sec_rva, len(descriptors))

    sec_off = opt_off + opt_size
    image[sec_off : sec_off + 8] = b".idata\x00\x00"
    struct.pack_into("<IIII", image, sec_off + 8, len(idata), sec_rva, raw_size, sec_raw_ptr)

    return bytes(image) + idata_padded


def _openssl_toc(
    tmp_path: Path,
    disk_names: tuple[str, ...],
    *,
    imported_names: tuple[str, ...] | None = None,
    stray_names: tuple[str, ...] | None = None,
) -> tuple[list[tuple[str, str, str]], Path, Path]:
    dlls = tmp_path / "DLLs"
    stray = tmp_path / "git" / "mingw64" / "bin"
    dlls.mkdir()
    stray.mkdir(parents=True)
    pe_imports = disk_names if imported_names is None else imported_names
    (dlls / "_ssl.pyd").write_bytes(_minimal_pe_with_imports(("KERNEL32.dll", *pe_imports)))
    for name in disk_names:
        (dlls / name).write_bytes(b"")
    stray_list = disk_names if stray_names is None else stray_names
    for name in stray_list:
        (stray / name).write_bytes(b"")
    toc: list[tuple[str, str, str]] = [("_ssl.pyd", str(dlls / "_ssl.pyd"), "EXTENSION")]
    toc += [(name, str(stray / name), "BINARY") for name in stray_list]
    return toc, dlls, stray


@pytest.mark.parametrize(
    "names",
    [
        ("libssl-3-x64.dll", "libcrypto-3-x64.dll"),
        ("libssl-3.dll", "libcrypto-3.dll"),
        ("libssl-1_1.dll", "libcrypto-1_1.dll"),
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
    toc, _dlls, _stray = _openssl_toc(
        tmp_path,
        disk_names=(),
        imported_names=("libssl-3.dll", "libcrypto-3.dll"),
        stray_names=(),
    )
    with pytest.raises(SystemExit):
        pin_openssl_pair(toc)


@pytest.mark.parametrize("present", ["libssl-3.dll", "libcrypto-3.dll"])
def test_the_pin_refuses_a_half_pair(tmp_path: Path, present: str) -> None:
    toc, _dlls, _stray = _openssl_toc(tmp_path, ("libssl-3.dll", "libcrypto-3.dll"))
    (tmp_path / "DLLs" / ("libcrypto-3.dll" if present == "libssl-3.dll" else "libssl-3.dll")).unlink()
    with pytest.raises(SystemExit):
        pin_openssl_pair(toc)


def test_the_pin_refuses_a_mixed_suffix_pair(tmp_path: Path) -> None:
    """A mixed-suffix pair beside `_ssl.pyd` must fail instead of leaving a stray DLL."""
    toc, _dlls, _stray = _openssl_toc(
        tmp_path,
        disk_names=("libssl-3.dll", "libcrypto-3-x64.dll"),
        imported_names=("libssl-3.dll", "libcrypto-3.dll"),
        stray_names=("libssl-3.dll", "libcrypto-3.dll"),
    )
    with pytest.raises(SystemExit, match="libcrypto-3.dll"):
        pin_openssl_pair(toc)


def test_the_pin_refuses_mixed_suffix_imports_even_when_both_files_exist(tmp_path: Path) -> None:
    toc, _dlls, _stray = _openssl_toc(
        tmp_path,
        disk_names=("libssl-3.dll", "libcrypto-3-x64.dll"),
        imported_names=("libssl-3.dll", "libcrypto-3-x64.dll"),
        stray_names=("libssl-3.dll", "libcrypto-3.dll"),
    )
    with pytest.raises(SystemExit, match="matching libssl/libcrypto pair"):
        pin_openssl_pair(toc)


def test_pe_imported_dlls_respects_declared_import_directory_size(tmp_path: Path) -> None:
    pe_bytes = bytearray(_minimal_pe_with_imports(("libssl-3.dll", "libcrypto-3.dll")))
    # Shrink DataDirectory[1].Size to 20 bytes (room for one descriptor, no null terminator).
    pe_off = struct.unpack_from("<I", pe_bytes, 0x3C)[0]
    struct.pack_into("<I", pe_bytes, pe_off + 24 + 112 + 12, 20)
    pe_path = tmp_path / "_ssl.pyd"
    pe_path.write_bytes(pe_bytes)
    with pytest.raises(ValueError, match="unterminated import directory"):
        pe_imported_dlls(pe_path)


def test_pe_imported_dlls_rejects_oversized_import_directory(tmp_path: Path) -> None:
    pe_bytes = bytearray(_minimal_pe_with_imports(("libssl-3.dll", "libcrypto-3.dll")))
    pe_off = struct.unpack_from("<I", pe_bytes, 0x3C)[0]
    struct.pack_into("<I", pe_bytes, pe_off + 24 + 112 + 12, len(pe_bytes) * 4)
    pe_path = tmp_path / "_ssl.pyd"
    pe_path.write_bytes(pe_bytes)
    with pytest.raises(ValueError, match="exceeding file-backed section data"):
        pe_imported_dlls(pe_path)


def test_the_pin_rejects_a_truncated_pe_image(tmp_path: Path) -> None:
    toc, dlls, _stray = _openssl_toc(tmp_path, ("libssl-3.dll", "libcrypto-3.dll"))
    ssl_path = dlls / "_ssl.pyd"
    ssl_path.write_bytes(ssl_path.read_bytes()[:-16])
    with pytest.raises(SystemExit, match="truncated section"):
        pin_openssl_pair(toc)


def test_pe_imported_dlls_rejects_empty_import_name(tmp_path: Path) -> None:
    pe_path = tmp_path / "_ssl.pyd"
    pe_path.write_bytes(_minimal_pe_with_imports(("", "libssl-3.dll", "libcrypto-3.dll")))
    with pytest.raises(ValueError, match="empty import name"):
        pe_imported_dlls(pe_path)


@pytest.mark.parametrize("pe32", [True, False], ids=["pe32", "pe32plus"])
def test_pe_imported_dlls_parses_both_pe32_and_pe32_plus(tmp_path: Path, pe32: bool) -> None:
    pe_path = tmp_path / "_ssl.pyd"
    pe_path.write_bytes(
        _minimal_pe_with_imports(("KERNEL32.dll", "libssl-3.dll", "libcrypto-3.dll"), pe32=pe32)
    )
    assert pe_imported_dlls(pe_path) == ["KERNEL32.dll", "libssl-3.dll", "libcrypto-3.dll"]


def test_the_pin_ignores_vendored_ssl_pyd_in_subfolder(tmp_path: Path) -> None:
    toc, dlls, _stray = _openssl_toc(tmp_path, ("libssl-3.dll", "libcrypto-3.dll"))
    vendored_ssl = ("vendor/_ssl.pyd", str(tmp_path / "missing" / "_ssl.pyd"), "EXTENSION")
    result = pin_openssl_pair([vendored_ssl, *toc])
    pair = {dest: Path(src).parent for dest, src, _ in result if dest.startswith("lib")}
    assert pair == {"libssl-3.dll": dlls, "libcrypto-3.dll": dlls}


def test_the_pin_ignores_extra_unimported_openssl_dlls_beside_ssl(tmp_path: Path) -> None:
    toc, dlls, _stray = _openssl_toc(
        tmp_path,
        disk_names=("libssl-3.dll", "libcrypto-3.dll", "libcrypto-3-x64.dll"),
        imported_names=("libssl-3.dll", "libcrypto-3.dll"),
        stray_names=("libssl-3.dll", "libcrypto-3.dll"),
    )
    result = pin_openssl_pair(toc)
    dests = {dest for dest, *_ in result if dest.lower().startswith("lib")}
    assert dests == {"libssl-3.dll", "libcrypto-3.dll"}
    assert all(Path(src).parent == dlls for dest, src, _ in result if dest in dests)


def test_the_pin_keeps_a_vendored_copy_in_a_subfolder(tmp_path: Path) -> None:
    toc, _dlls, _stray = _openssl_toc(tmp_path, ("libssl-3.dll", "libcrypto-3.dll"))
    vendored = ("somepkg/libcrypto-3.dll", str(tmp_path / "vendor.dll"), "BINARY")
    result = pin_openssl_pair([*toc, vendored])
    assert vendored in result
    assert [d for d, *_ in result].count("libcrypto-3.dll") == 1


def test_the_pin_keeps_the_original_case_of_the_file_name(tmp_path: Path) -> None:
    toc, dlls, _stray = _openssl_toc(
        tmp_path,
        disk_names=("LibSSL-3.dll", "LibCrypto-3.dll"),
        imported_names=("libssl-3.dll", "libcrypto-3.dll"),
        stray_names=("LibSSL-3.dll", "LibCrypto-3.dll"),
    )
    toc.append(("libssl-3.dll", str(tmp_path / "x.dll"), "BINARY"))
    result = pin_openssl_pair(toc)
    dests = {dest for dest, *_ in result if dest.lower().startswith("lib")}
    assert dests == {"LibSSL-3.dll", "LibCrypto-3.dll"}
    assert all(Path(src).parent == dlls for dest, src, _ in result if dest in dests)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PE import check")
def test_pe_imported_dlls_reads_real_ssl_extension() -> None:
    import _ssl

    ssl_path = Path(_ssl.__file__)
    imported = {name.lower() for name in pe_imported_dlls(ssl_path)}
    assert any(name.startswith("libssl-3") and name.endswith(".dll") for name in imported)
    assert any(name.startswith("libcrypto-3") and name.endswith(".dll") for name in imported)
