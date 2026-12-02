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
from collections.abc import Iterable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

import pytest
from installer.openssl_pin import pe_imported_dlls, pin_openssl_pair, pin_openssl_tocs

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
PIN_LINE = "a.binaries, a.datas = pin_openssl_tocs(list(a.binaries), list(a.datas))\n"


def _minimal_pe_with_imports(dll_names: tuple[str, ...], *, pe32: bool = False) -> bytes:
    """Build a minimal valid PE32 or PE32+ image whose import directory lists ``dll_names``."""
    pe_off = 0x80
    opt_size = 0xE0 if pe32 else 0xF0  # standard optional header with 16 data directories
    sec_rva = 0x1000
    sec_raw_ptr = 0x200

    # Build .idata section: (len(dll_names) + 1) descriptors, then a dummy IAT, then NUL names.
    iat_rel_off = (len(dll_names) + 1) * 20
    iat_size = max(8, len(dll_names) * 8)
    names_rel_off = iat_rel_off + iat_size
    name_blobs = bytearray()
    descriptors = bytearray()
    for idx, dll in enumerate(dll_names):
        name_rva = sec_rva + names_rel_off + len(name_blobs)
        iat_rva = sec_rva + iat_rel_off + idx * 8
        name_blobs.extend(dll.encode("ascii") + b"\x00")
        descriptors.extend(struct.pack("<IIIII", 0, 0, 0, name_rva, iat_rva))
    descriptors.extend(b"\x00" * 20)
    idata = bytes(descriptors + (b"\x00" * iat_size) + name_blobs)
    raw_size = max(0x200, ((len(idata) + 0x1FF) // 0x200) * 0x200)
    idata_padded = idata.ljust(raw_size, b"\x00")

    image = bytearray(sec_raw_ptr)
    image[0:2] = b"MZ"
    struct.pack_into("<I", image, 0x3C, pe_off)
    image[pe_off : pe_off + 4] = b"PE\x00\x00"
    machine = 0x014C if pe32 else 0x8664
    struct.pack_into("<HHIIIHH", image, pe_off + 4, machine, 1, 0, 0, 0, opt_size, 0x2022)

    opt_off = pe_off + 24
    aligned_image_size = sec_rva + ((raw_size + 0xFFF) // 0x1000) * 0x1000
    struct.pack_into("<II", image, opt_off + 32, 0x1000, 0x200)  # SectionAlignment, FileAlignment
    struct.pack_into("<I", image, opt_off + 56, aligned_image_size)  # SizeOfImage
    struct.pack_into("<I", image, opt_off + 60, sec_raw_ptr)  # SizeOfHeaders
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


def check_openssl_pin_call_site(source: str, tmp_path: Path) -> None:
    """Execute ``source`` with stub PyInstaller callables and verify pinned DLLs reach COLLECT."""
    names = ("libssl-3.dll", "libcrypto-3.dll")
    stray_toc, dlls, stray = _openssl_toc(tmp_path, names)
    unrelated = ("unrelated.dll", str(tmp_path / "unrelated.dll"), "BINARY")
    other_openssl = ("libcrypto-3-x64.dll", str(tmp_path / "other_openssl.dll"), "BINARY")
    vendored = ("somepkg/libcrypto-3.dll", str(tmp_path / "vendor.dll"), "BINARY")
    stray_toc.extend([unrelated, other_openssl, vendored])
    stray_symlink = ("libssl-3.dll", str(stray / "libssl-3.dll"), "SYMLINK")
    unrelated_symlink = ("unrelated.link", str(tmp_path / "unrelated.link"), "SYMLINK")
    sample_data = ("resources/sample.qm", str(tmp_path / "sample.qm"), "DATA")
    exe_sentinel = SimpleNamespace(dependencies=[])
    analysis_holder: list[SimpleNamespace] = []
    pin_inputs: list[tuple[list[tuple[str, str, str]], list[tuple[str, str, str]]]] = []
    collect_args_seen: list[tuple[object, ...]] = []
    raw_collected_rows: list[tuple[str, str, str]] = []
    collect_calls = 0

    def wrapped_pin_openssl_tocs(
        binaries: Iterable[tuple[str, str, str]],
        datas: Iterable[tuple[str, str, str]],
    ) -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str]]]:
        b_list = list(binaries)
        d_list = list(datas)
        pin_inputs.append((b_list, d_list))
        return pin_openssl_tocs(b_list, d_list)

    def fake_exe(*args: object, **_kwargs: object) -> SimpleNamespace:
        deps: list[tuple[str, str, str]] = []
        for arg in args:
            if isinstance(arg, (str, bytes)) or not isinstance(arg, Iterable):
                continue
            for entry in arg:
                if isinstance(entry, tuple) and len(entry) == 3:
                    deps.append(entry)
        exe_sentinel.dependencies = deps
        return exe_sentinel

    def fake_analysis(*_args: object, **_kwargs: object) -> SimpleNamespace:
        obj = SimpleNamespace(
            binaries=list(stray_toc),
            pure=[],
            zipped_data=[],
            datas=[stray_symlink, unrelated_symlink, sample_data],
            zipfiles=[],
            scripts=[],
        )
        analysis_holder.append(obj)
        return obj

    def _consume_toc_entries(entries: Iterable[object]) -> None:
        for entry in entries:
            if isinstance(entry, tuple) and len(entry) == 3:
                raw_collected_rows.append(entry)

    def fake_collect(*args: object, **_kwargs: object) -> SimpleNamespace:
        nonlocal collect_calls
        collect_calls += 1
        collect_args_seen.append(args)
        for arg in args:
            if arg is exe_sentinel:
                _consume_toc_entries(exe_sentinel.dependencies)
                continue
            if isinstance(arg, (str, bytes)) or not isinstance(arg, Iterable):
                raise AssertionError(f"COLLECT received invalid non-TOC argument: {arg!r}")
            _consume_toc_entries(arg)
        return SimpleNamespace()

    hooks_mod = ModuleType("PyInstaller.utils.hooks")
    hooks_mod.collect_submodules = lambda _pkg: []  # type: ignore[attr-defined]
    hooks_mod.copy_metadata = lambda _dist: []  # type: ignore[attr-defined]
    utils_mod = ModuleType("PyInstaller.utils")
    utils_mod.hooks = hooks_mod  # type: ignore[attr-defined]
    pyi_mod = ModuleType("PyInstaller")
    pyi_mod.utils = utils_mod  # type: ignore[attr-defined]

    build_env_mod = ModuleType("build_environment")
    build_env_mod.warn_if_unpinned = lambda: None  # type: ignore[attr-defined]
    runtime_mod = ModuleType("runtime_closure")
    runtime_mod.runtime_distribution_names = lambda: []  # type: ignore[attr-defined]
    inv_mod = ModuleType("frozen_inventory")
    inv_mod.MANIFEST_NAME = "manifest.json"  # type: ignore[attr-defined]
    inv_mod.collected_metadata = lambda *_a, **_kw: ([], {})  # type: ignore[attr-defined]
    inv_mod.write_manifest = lambda *_a, **_kw: None  # type: ignore[attr-defined]

    pin_mod = ModuleType("openssl_pin")
    pin_mod.pin_openssl_tocs = wrapped_pin_openssl_tocs  # type: ignore[attr-defined]
    pin_mod.pin_openssl_pair = pin_openssl_pair  # type: ignore[attr-defined]

    work = tmp_path / "work"
    work.mkdir()
    namespace: dict[str, object] = {
        "SPECPATH": str(ROOT / "installer"),
        "workpath": str(work),
        "Analysis": fake_analysis,
        "PYZ": lambda *_a, **_kw: SimpleNamespace(toc=[]),
        "EXE": fake_exe,
        "COLLECT": fake_collect,
    }
    stub_modules = {
        "PyInstaller": pyi_mod,
        "PyInstaller.utils": utils_mod,
        "PyInstaller.utils.hooks": hooks_mod,
        "build_environment": build_env_mod,
        "openssl_pin": pin_mod,
        "runtime_closure": runtime_mod,
        "frozen_inventory": inv_mod,
    }
    with patch.dict(sys.modules, stub_modules):
        exec(compile(source, str(SPEC), "exec"), namespace)

    assert collect_calls == 1, f"expected 1 COLLECT call, got {collect_calls}"
    assert len(analysis_holder) == 1
    assert len(pin_inputs) == 1, f"expected 1 pin_openssl_tocs call, got {len(pin_inputs)}"
    assert pin_inputs[0] == (
        list(stray_toc),
        [stray_symlink, unrelated_symlink, sample_data],
    ), "pin_openssl_tocs must receive the full analyzed binaries and datas"
    collect_ast_calls = [
        n
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "COLLECT"
    ]
    assert len(collect_ast_calls) == 1
    assert any(
        isinstance(arg, ast.Attribute)
        and isinstance(arg.value, ast.Name)
        and arg.value.id == "a"
        and arg.attr == "binaries"
        for arg in collect_ast_calls[0].args
    ), "COLLECT(...) must literally pass `a.binaries`"
    assert any(arg is analysis_holder[0].binaries for arg in collect_args_seen[0]), (
        "COLLECT must receive `a.binaries` directly"
    )
    expected_openssl = [(name, str(dlls / name), "BINARY") for name in names]
    expected_binaries = [
        ("_ssl.pyd", str(dlls / "_ssl.pyd"), "EXTENSION"),
        unrelated,
        other_openssl,
        vendored,
        *expected_openssl,
    ]
    assert sorted(analysis_holder[0].binaries) == sorted(expected_binaries), (
        f"`a.binaries` has unexpected entries: {analysis_holder[0].binaries}"
    )
    expected_all_rows = [
        *expected_binaries,
        unrelated_symlink,
        sample_data,
        ("manifest.json", str(work / "manifest.json"), "DATA"),
    ]
    assert sorted(raw_collected_rows) == sorted(expected_all_rows), (
        f"COLLECT received unexpected raw rows: {raw_collected_rows}"
    )


@pytest.mark.guard
def test_the_spec_pins_the_openssl_pair_at_the_right_place(tmp_path: Path) -> None:
    """PF-CI-22: executing the spec must deliver the pinned OpenSSL pair to COLLECT."""
    check_openssl_pin_call_site(SPEC.read_text(encoding="utf-8"), tmp_path)


@pytest.mark.parametrize(
    "mutant",
    [
        "deleted",
        "after_collect",
        "result_discarded",
        "wrong_input",
        "sliced_input",
        "openssl_filtered_before_pin",
        "empty_datas_input",
        "symlinks_filtered_before_pin",
        "symlink_not_stripped",
        "restored_before_collect",
        "setattr_restored_before_collect",
        "alias_mutated_before_collect",
        "annotated_alias_mutated_before_collect",
        "nested_alias_mutated_before_collect",
        "helper_mutated_before_collect",
        "ssl_pyd_dropped_after_pin",
        "subfolder_dropped_after_pin",
        "dependency_row_appended",
        "dot_slash_dependency_row_appended",
        "saved_pinned_and_restored_a_binaries",
        "moved_to_datas_before_collect",
        "exe_receives_original_binaries",
        "collect_uses_other_binaries",
        "collect_extra_binaries_arg",
        "collect_extra_tuple_arg",
    ],
)
def test_the_call_site_check_fails_for_a_broken_spec(mutant: str, tmp_path: Path) -> None:
    source = SPEC.read_text(encoding="utf-8")
    assert source.count(PIN_LINE) == 1
    if mutant == "deleted":
        broken = source.replace(PIN_LINE, "")
    elif mutant == "after_collect":
        broken = source.replace(PIN_LINE, "") + "\n" + PIN_LINE
    elif mutant == "result_discarded":
        broken = source.replace(PIN_LINE, "pin_openssl_tocs(list(a.binaries), list(a.datas))\n")
    elif mutant == "wrong_input":
        broken = source.replace(
            PIN_LINE, "a.binaries, a.datas = pin_openssl_tocs([], list(a.datas))\n"
        )
    elif mutant == "sliced_input":
        broken = source.replace(
            PIN_LINE, "a.binaries, a.datas = pin_openssl_tocs(list(a.binaries)[:1], list(a.datas))\n"
        )
    elif mutant == "openssl_filtered_before_pin":
        broken = source.replace(
            PIN_LINE,
            'a.binaries = [b for b in a.binaries if not b[0].lower().startswith(("libssl", "libcrypto"))]\n'
            + PIN_LINE,
        )
    elif mutant == "empty_datas_input":
        broken = source.replace(
            PIN_LINE, "a.binaries, a.datas = pin_openssl_tocs(list(a.binaries), [])\n"
        )
    elif mutant == "symlinks_filtered_before_pin":
        broken = source.replace(
            PIN_LINE,
            'a.datas = [d for d in a.datas if d[2] != "SYMLINK"]\n' + PIN_LINE,
        )
    elif mutant == "symlink_not_stripped":
        broken = source.replace(
            PIN_LINE, "a.binaries = pin_openssl_tocs(list(a.binaries), list(a.datas))[0]\n"
        )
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
    elif mutant == "helper_mutated_before_collect":
        broken = source.replace(
            PIN_LINE,
            f"_orig_bins = list(a.binaries)\n{PIN_LINE}def _restore(b):\n    b[:] = _orig_bins\n_restore(a.binaries)\n",
        )
    elif mutant == "ssl_pyd_dropped_after_pin":
        broken = source.replace(
            PIN_LINE,
            f'{PIN_LINE}a.binaries = [b for b in a.binaries if b[0] != "_ssl.pyd"]\n',
        )
    elif mutant == "subfolder_dropped_after_pin":
        broken = source.replace(
            PIN_LINE,
            f'{PIN_LINE}a.binaries = [b for b in a.binaries if "/" not in b[0] and "\\\\" not in b[0]]\n',
        )
    elif mutant == "dependency_row_appended":
        broken = source.replace(
            PIN_LINE,
            f'{PIN_LINE}a.binaries.append(("libssl-3.dll", "", "DEPENDENCY"))\n',
        )
    elif mutant == "dot_slash_dependency_row_appended":
        broken = source.replace(
            PIN_LINE,
            f'{PIN_LINE}a.binaries.append(("./libssl-3.dll", "OtherApp.exe", "DEPENDENCY"))\n',
        )
    elif mutant == "saved_pinned_and_restored_a_binaries":
        broken = source.replace(
            PIN_LINE,
            f"_orig_bins = list(a.binaries)\n{PIN_LINE}_pinned_bins = a.binaries\na.binaries = _orig_bins\n",
        ).replace("    a.binaries,\n", "    _pinned_bins,\n", 1)
    elif mutant == "moved_to_datas_before_collect":
        broken = source.replace(
            PIN_LINE,
            f"{PIN_LINE}_moved = [b for b in a.binaries if b[0].startswith('lib')]\n"
            "a.binaries = [b for b in a.binaries if not b[0].startswith('lib')]\n"
            "a.datas.extend(_moved)\n",
        )
    elif mutant == "exe_receives_original_binaries":
        broken = source.replace(
            PIN_LINE,
            f"_orig_bins = list(a.binaries)\n{PIN_LINE}",
        ).replace("    [],\n", "    _orig_bins,\n", 1)
    elif mutant == "collect_uses_other_binaries":
        broken = source.replace(
            PIN_LINE,
            f"_orig_bins = list(a.binaries)\n{PIN_LINE}",
        ).replace("    a.binaries,\n", "    _orig_bins,\n", 1)
    elif mutant == "collect_extra_binaries_arg":
        broken = source.replace(
            PIN_LINE,
            f"_orig_bins = list(a.binaries)\n{PIN_LINE}",
        ).replace("    a.binaries,\n", "    _orig_bins,\n    a.binaries,\n", 1)
    else:
        broken = source.replace(
            PIN_LINE,
            f"_orig_bins = list(a.binaries)\n{PIN_LINE}",
        ).replace("    a.binaries,\n", "    tuple(_orig_bins),\n    a.binaries,\n", 1)
    assert broken != source
    with pytest.raises(AssertionError):
        check_openssl_pin_call_site(broken, tmp_path)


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


def test_pe_imported_dlls_rejects_zero_size_of_image(tmp_path: Path) -> None:
    pe_bytes = bytearray(_minimal_pe_with_imports(("libssl-3.dll", "libcrypto-3.dll")))
    pe_off = struct.unpack_from("<I", pe_bytes, 0x3C)[0]
    struct.pack_into("<I", pe_bytes, pe_off + 24 + 56, 0)
    pe_path = tmp_path / "_ssl.pyd"
    pe_path.write_bytes(pe_bytes)
    with pytest.raises(ValueError, match="zero SizeOfImage"):
        pe_imported_dlls(pe_path)


def test_pe_imported_dlls_rejects_misaligned_size_of_image(tmp_path: Path) -> None:
    pe_bytes = bytearray(_minimal_pe_with_imports(("libssl-3.dll", "libcrypto-3.dll")))
    pe_off = struct.unpack_from("<I", pe_bytes, 0x3C)[0]
    (size_of_image,) = struct.unpack_from("<I", pe_bytes, pe_off + 24 + 56)
    struct.pack_into("<I", pe_bytes, pe_off + 24 + 56, size_of_image - 1)
    pe_path = tmp_path / "_ssl.pyd"
    pe_path.write_bytes(pe_bytes)
    with pytest.raises(ValueError, match="not aligned to SectionAlignment"):
        pe_imported_dlls(pe_path)


def test_the_pin_rejects_zero_size_of_headers(tmp_path: Path) -> None:
    toc, dlls, _stray = _openssl_toc(tmp_path, ("libssl-3.dll", "libcrypto-3.dll"))
    ssl_path = dlls / "_ssl.pyd"
    pe_bytes = bytearray(ssl_path.read_bytes())
    pe_off = struct.unpack_from("<I", pe_bytes, 0x3C)[0]
    struct.pack_into("<I", pe_bytes, pe_off + 24 + 60, 0)
    ssl_path.write_bytes(pe_bytes)
    with pytest.raises(SystemExit, match="invalid SizeOfHeaders"):
        pin_openssl_pair(toc)


def test_the_pin_rejects_zero_section_alignment(tmp_path: Path) -> None:
    toc, dlls, _stray = _openssl_toc(tmp_path, ("libssl-3.dll", "libcrypto-3.dll"))
    ssl_path = dlls / "_ssl.pyd"
    pe_bytes = bytearray(ssl_path.read_bytes())
    pe_off = struct.unpack_from("<I", pe_bytes, 0x3C)[0]
    struct.pack_into("<I", pe_bytes, pe_off + 24 + 32, 0)
    ssl_path.write_bytes(pe_bytes)
    with pytest.raises(SystemExit, match="invalid SectionAlignment"):
        pin_openssl_pair(toc)


def test_the_pin_rejects_mismatched_subpage_alignment(tmp_path: Path) -> None:
    toc, dlls, _stray = _openssl_toc(tmp_path, ("libssl-3.dll", "libcrypto-3.dll"))
    ssl_path = dlls / "_ssl.pyd"
    pe_bytes = bytearray(ssl_path.read_bytes())
    pe_off = struct.unpack_from("<I", pe_bytes, 0x3C)[0]
    struct.pack_into("<I", pe_bytes, pe_off + 24 + 32, 0x800)
    ssl_path.write_bytes(pe_bytes)
    with pytest.raises(SystemExit, match="sub-page SectionAlignment"):
        pin_openssl_pair(toc)


def test_the_pin_rejects_misaligned_section_raw_data(tmp_path: Path) -> None:
    toc, dlls, _stray = _openssl_toc(tmp_path, ("libssl-3.dll", "libcrypto-3.dll"))
    ssl_path = dlls / "_ssl.pyd"
    pe_bytes = bytearray(ssl_path.read_bytes())
    pe_off = struct.unpack_from("<I", pe_bytes, 0x3C)[0]
    opt_size = struct.unpack_from("<H", pe_bytes, pe_off + 20)[0]
    sec_off = pe_off + 24 + opt_size
    (raw_size,) = struct.unpack_from("<I", pe_bytes, sec_off + 16)
    struct.pack_into("<I", pe_bytes, sec_off + 16, raw_size - 1)
    ssl_path.write_bytes(pe_bytes)
    with pytest.raises(SystemExit, match="misaligned section"):
        pin_openssl_pair(toc)


def test_pe_imported_dlls_rejects_section_outside_size_of_image(tmp_path: Path) -> None:
    pe_bytes = bytearray(_minimal_pe_with_imports(("libssl-3.dll", "libcrypto-3.dll")))
    pe_off = struct.unpack_from("<I", pe_bytes, 0x3C)[0]
    opt_size = struct.unpack_from("<H", pe_bytes, pe_off + 20)[0]
    sec_off = pe_off + 24 + opt_size
    # Add a second non-import section (.reloc) whose RVA lies far past SizeOfImage.
    struct.pack_into("<H", pe_bytes, pe_off + 6, 2)
    reloc_hdr = bytearray(40)
    reloc_hdr[0:8] = b".reloc\x00\x00"
    struct.pack_into("<IIII", reloc_hdr, 8, 0x100, 0x10000000, 0, 0)
    pe_bytes[sec_off + 40 : sec_off + 80] = reloc_hdr
    pe_path = tmp_path / "_ssl.pyd"
    pe_path.write_bytes(pe_bytes)
    with pytest.raises(ValueError, match="exceeding SizeOfImage"):
        pe_imported_dlls(pe_path)


def test_pe_imported_dlls_rejects_overlapping_section_rvas(tmp_path: Path) -> None:
    pe_bytes = bytearray(_minimal_pe_with_imports(("libssl-3.dll", "libcrypto-3.dll")))
    pe_off = struct.unpack_from("<I", pe_bytes, 0x3C)[0]
    opt_size = struct.unpack_from("<H", pe_bytes, pe_off + 20)[0]
    sec_off = pe_off + 24 + opt_size
    # Duplicate the single section header right after it and bump NumberOfSections to 2.
    struct.pack_into("<H", pe_bytes, pe_off + 6, 2)
    pe_bytes[sec_off + 40 : sec_off + 80] = pe_bytes[sec_off : sec_off + 40]
    pe_path = tmp_path / "_ssl.pyd"
    pe_path.write_bytes(pe_bytes)
    with pytest.raises(ValueError, match="overlapping section virtual ranges"):
        pe_imported_dlls(pe_path)


def test_pe_imported_dlls_rejects_zero_first_thunk(tmp_path: Path) -> None:
    pe_bytes = bytearray(_minimal_pe_with_imports(("libssl-3.dll", "libcrypto-3.dll")))
    # Zero FirstThunk (offset +16 of the first descriptor at section raw ptr 0x200).
    struct.pack_into("<I", pe_bytes, 0x200 + 16, 0)
    pe_path = tmp_path / "_ssl.pyd"
    pe_path.write_bytes(pe_bytes)
    with pytest.raises(ValueError, match="invalid import FirstThunk"):
        pe_imported_dlls(pe_path)


def test_pe_imported_dlls_rejects_truncated_first_thunk_slot(tmp_path: Path) -> None:
    pe_bytes = bytearray(_minimal_pe_with_imports(("libssl-3.dll", "libcrypto-3.dll")))
    # Point FirstThunk 1 byte before the end of the .idata section (0x1000 + 0x200 - 1).
    struct.pack_into("<I", pe_bytes, 0x200 + 16, 0x11FF)
    pe_path = tmp_path / "_ssl.pyd"
    pe_path.write_bytes(pe_bytes)
    with pytest.raises(ValueError, match="invalid import FirstThunk"):
        pe_imported_dlls(pe_path)


def test_pe_imported_dlls_rejects_truncated_original_first_thunk_slot(tmp_path: Path) -> None:
    pe_bytes = bytearray(_minimal_pe_with_imports(("libssl-3.dll", "libcrypto-3.dll")))
    # Point OriginalFirstThunk (offset +0 of descriptor) 1 byte before end of .idata.
    struct.pack_into("<I", pe_bytes, 0x200, 0x11FF)
    pe_path = tmp_path / "_ssl.pyd"
    pe_path.write_bytes(pe_bytes)
    with pytest.raises(ValueError, match="invalid import OriginalFirstThunk"):
        pe_imported_dlls(pe_path)


def test_pe_imported_dlls_rejects_data_directories_overflowing_optional_header(
    tmp_path: Path,
) -> None:
    pe_bytes = bytearray(_minimal_pe_with_imports(("libssl-3.dll", "libcrypto-3.dll")))
    pe_off = struct.unpack_from("<I", pe_bytes, 0x3C)[0]
    struct.pack_into("<I", pe_bytes, pe_off + 24 + 108, 17)
    pe_path = tmp_path / "_ssl.pyd"
    pe_path.write_bytes(pe_bytes)
    with pytest.raises(ValueError, match="exceeding SizeOfOptionalHeader"):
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
    vendored_symlink = ("somepkg/libssl-3.dll", str(tmp_path / "vendor_ssl.dll"), "SYMLINK")
    bins, datas = pin_openssl_tocs([*toc, vendored], [vendored_symlink])
    assert vendored in bins
    assert vendored_symlink in datas
    assert [d for d, *_ in bins].count("libcrypto-3.dll") == 1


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
