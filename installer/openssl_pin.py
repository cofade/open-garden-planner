"""Pin the OpenSSL pair beside ``_ssl.pyd`` into the frozen bundle (PF-CI-22).

A build started from a shell that has another program's OpenSSL on ``PATH``
(Git for Windows puts ``mingw64/bin`` there) can end up bundling that program's
same-named ``libssl``/``libcrypto`` pair next to a ``_ssl.pyd`` built for a
different OpenSSL release. ``import ssl`` then dies in the frozen exe with
``0xc0000139`` (entry point not found). The route by which the stray pair enters
the bundle's file list is not identified (likely another binary resolving the
DLL from ``PATH``, the first entry winning); this helper makes the route
irrelevant by reading the exact OpenSSL DLL filenames imported by ``_ssl.pyd``
and bundling those files from the directory beside ``_ssl.pyd``.

``installer/ogp.spec`` imports this module the same way it imports
``build_environment``, and ``tests/unit/test_packaging_metadata.py`` imports it
and parses the spec to pin the call site.
"""

from __future__ import annotations

import posixpath
import re
import struct
from collections.abc import Iterable
from pathlib import Path

_PAIR = re.compile(r"lib(ssl|crypto)(-(?:3|1_1).*\.dll)", re.IGNORECASE)


def _normalize_dest(dest: str) -> str:
    return posixpath.normpath(dest.replace("\\", "/"))


def _is_top_level(dest: str) -> bool:
    norm = _normalize_dest(dest)
    return "/" not in norm and norm not in {".", ".."}


def pe_imported_dlls(path: Path) -> list[str]:
    """Return DLL filenames listed in a Windows PE file's import directory."""
    data = path.read_bytes()
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise ValueError(f"{path} is not a PE image (missing MZ header)")
    (pe_off,) = struct.unpack_from("<I", data, 0x3C)
    if pe_off + 24 > len(data) or data[pe_off : pe_off + 4] != b"PE\x00\x00":
        raise ValueError(f"{path} is not a PE image (missing PE signature)")

    num_sections = struct.unpack_from("<H", data, pe_off + 6)[0]
    opt_size = struct.unpack_from("<H", data, pe_off + 20)[0]
    opt_off = pe_off + 24
    if opt_off + opt_size > len(data) or opt_size < 2:
        raise ValueError(f"{path} has a truncated optional header")

    (magic,) = struct.unpack_from("<H", data, opt_off)
    if magic == 0x10B:  # PE32
        num_rva_off = opt_off + 92
        dd_off = opt_off + 96
        thunk_size = 4
    elif magic == 0x20B:  # PE32+
        num_rva_off = opt_off + 108
        dd_off = opt_off + 112
        thunk_size = 8
    else:
        raise ValueError(f"{path} has unsupported PE magic 0x{magic:x}")

    if dd_off + 16 > opt_off + opt_size:
        return []
    sec_align, file_align = struct.unpack_from("<II", data, opt_off + 32)
    if not (512 <= file_align <= 65536 and (file_align & (file_align - 1)) == 0):
        raise ValueError(f"{path} has invalid FileAlignment ({file_align})")
    if not (sec_align >= file_align and (sec_align & (sec_align - 1)) == 0):
        raise ValueError(
            f"{path} has invalid SectionAlignment ({sec_align}) for FileAlignment ({file_align})"
        )
    if sec_align < 0x1000 and sec_align != file_align:
        raise ValueError(
            f"{path} has sub-page SectionAlignment (0x{sec_align:x}) != FileAlignment (0x{file_align:x})"
        )
    (size_of_image,) = struct.unpack_from("<I", data, opt_off + 56)
    (size_of_headers,) = struct.unpack_from("<I", data, opt_off + 60)
    if size_of_image == 0:
        raise ValueError(f"{path} has zero SizeOfImage")
    if size_of_image % sec_align != 0:
        raise ValueError(
            f"{path} has SizeOfImage (0x{size_of_image:x}) not aligned to "
            f"SectionAlignment (0x{sec_align:x})"
        )
    if size_of_headers % file_align != 0:
        raise ValueError(
            f"{path} has SizeOfHeaders (0x{size_of_headers:x}) not aligned to "
            f"FileAlignment (0x{file_align:x})"
        )
    (num_rva,) = struct.unpack_from("<I", data, num_rva_off)
    if dd_off + num_rva * 8 > opt_off + opt_size:
        raise ValueError(
            f"{path} declares {num_rva} data directories exceeding SizeOfOptionalHeader ({opt_size})"
        )
    if num_rva <= 1:
        return []

    import_rva, import_size = struct.unpack_from("<II", data, dd_off + 8)
    if import_rva == 0 or import_size == 0:
        return []
    if import_rva + import_size > size_of_image:
        raise ValueError(
            f"{path} has import directory range 0x{import_rva:x}+{import_size} "
            f"exceeding SizeOfImage (0x{size_of_image:x})"
        )

    sec_off = opt_off + opt_size
    sec_table_end = sec_off + num_sections * 40
    if sec_table_end > len(data):
        raise ValueError(f"{path} has truncated section headers")
    if size_of_headers < sec_table_end or size_of_headers > len(data) or size_of_headers > size_of_image:
        raise ValueError(
            f"{path} has invalid SizeOfHeaders ({size_of_headers}) for "
            f"section table end {sec_table_end}, file size {len(data)}, SizeOfImage {size_of_image}"
        )

    sections: list[tuple[int, int, int]] = []
    mapped_spans: list[tuple[int, int]] = []
    for i in range(num_sections):
        entry_off = sec_off + i * 40
        vsize, vaddr, raw_size, raw_ptr = struct.unpack_from("<IIII", data, entry_off + 8)
        if raw_size:
            if raw_size % file_align != 0 or raw_ptr % file_align != 0:
                raise ValueError(
                    f"{path} has misaligned section {i} raw range "
                    f"(0x{raw_ptr:x}+0x{raw_size:x} for FileAlignment 0x{file_align:x})"
                )
            if sec_align < 0x1000 and raw_ptr != vaddr:
                raise ValueError(
                    f"{path} has sub-page section {i} with PointerToRawData (0x{raw_ptr:x}) != "
                    f"VirtualAddress (0x{vaddr:x})"
                )
            if raw_ptr + raw_size > len(data):
                raise ValueError(
                    f"{path} has truncated section {i} "
                    f"(raw range {raw_ptr}+{raw_size} exceeds file size {len(data)})"
                )
        span = max(vsize, raw_size)
        if span > 0:
            if vaddr % sec_align != 0:
                raise ValueError(
                    f"{path} has section {i} VirtualAddress 0x{vaddr:x} not aligned to "
                    f"SectionAlignment (0x{sec_align:x})"
                )
            if vaddr + span > size_of_image:
                raise ValueError(
                    f"{path} has section {i} virtual range 0x{vaddr:x}+0x{span:x} "
                    f"exceeding SizeOfImage (0x{size_of_image:x})"
                )
            mapped_spans.append((vaddr, vaddr + span))
        sections.append((vaddr, raw_size, raw_ptr))

    mapped_spans.sort()
    for (prev_start, prev_end), (curr_start, _curr_end) in zip(
        mapped_spans, mapped_spans[1:], strict=False
    ):
        if curr_start < prev_end:
            raise ValueError(
                f"{path} has overlapping section virtual ranges "
                f"(0x{prev_start:x}..0x{prev_end:x} overlaps 0x{curr_start:x})"
            )

    def rva_to_slice(rva: int) -> tuple[int, int] | None:
        if rva >= size_of_image:
            return None
        for vaddr, raw_size, raw_ptr in sections:
            if vaddr <= rva < vaddr + raw_size:
                off = raw_ptr + (rva - vaddr)
                if 0 <= off < len(data):
                    avail = min(raw_size - (rva - vaddr), len(data) - off, size_of_image - rva)
                    return off, avail
        return None

    desc_loc = rva_to_slice(import_rva)
    if desc_loc is None:
        raise ValueError(f"{path} has unmapped import directory RVA 0x{import_rva:x}")
    desc_off, sec_avail = desc_loc
    if import_size > sec_avail:
        raise ValueError(
            f"{path} has import directory size ({import_size}) exceeding "
            f"file-backed section data ({sec_avail})"
        )
    dir_end = desc_off + import_size

    dlls: list[str] = []
    terminated = False
    while desc_off + 20 <= dir_end:
        orig_first, time_stamp, fwd_chain, name_rva, first_thunk = struct.unpack_from(
            "<IIIII", data, desc_off
        )
        if not (orig_first or time_stamp or fwd_chain or name_rva or first_thunk):
            terminated = True
            break
        iat_loc = rva_to_slice(first_thunk) if first_thunk else None
        if iat_loc is None or iat_loc[1] < thunk_size:
            raise ValueError(f"{path} has invalid import FirstThunk RVA 0x{first_thunk:x}")
        if orig_first:
            ilt_loc = rva_to_slice(orig_first)
            if ilt_loc is None or ilt_loc[1] < thunk_size:
                raise ValueError(
                    f"{path} has invalid import OriginalFirstThunk RVA 0x{orig_first:x}"
                )
        name_loc = rva_to_slice(name_rva)
        if name_loc is None:
            raise ValueError(f"{path} has unmapped import name RVA 0x{name_rva:x}")
        name_off, name_avail = name_loc
        end = data.find(b"\x00", name_off, name_off + name_avail)
        if end == -1:
            raise ValueError(f"{path} has unterminated import name at 0x{name_off:x}")
        if end == name_off:
            raise ValueError(f"{path} has empty import name at 0x{name_off:x}")
        dlls.append(data[name_off:end].decode("ascii", errors="strict"))
        desc_off += 20
    if not terminated:
        raise ValueError(
            f"{path} has an unterminated import directory within its declared size ({import_size})"
        )
    return dlls


def _resolve_openssl_pair(
    entries: list[tuple[str, str, str]],
) -> dict[str, Path] | None:
    """Return ``{lower_name: path}`` beside top-level ``_ssl.pyd``, or ``None`` if absent."""
    ssl_path: Path | None = None
    for dest, src, _kind in entries:
        if _is_top_level(dest) and _normalize_dest(dest).lower() == "_ssl.pyd":
            ssl_path = Path(src)
            break
    if ssl_path is None:
        return None

    try:
        imported = pe_imported_dlls(ssl_path)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise SystemExit(
            f"PF-CI-22: cannot read OpenSSL imports from {ssl_path}: {exc}"
        ) from exc

    required_by_lower: dict[str, str] = {}
    halves: set[str] = set()
    suffixes: set[str] = set()
    for name in imported:
        if m := _PAIR.fullmatch(name):
            required_by_lower.setdefault(name.lower(), name)
            halves.add(m.group(1).lower())
            suffixes.add(m.group(2).lower())

    if halves != {"ssl", "crypto"} or len(required_by_lower) != 2 or len(suffixes) != 1:
        raise SystemExit(
            f"PF-CI-22: expected one matching libssl/libcrypto pair imported by "
            f"{ssl_path}, found {sorted(required_by_lower.values())}"
        )

    ssl_dir = ssl_path.parent
    on_disk: dict[str, list[Path]] = {}
    for p in ssl_dir.iterdir():
        if p.is_file():
            on_disk.setdefault(p.name.lower(), []).append(p)

    pair: dict[str, Path] = {}
    missing: list[str] = []
    for key, req_name in required_by_lower.items():
        candidates = on_disk.get(key, [])
        if not candidates:
            missing.append(req_name)
        elif len(candidates) == 1:
            pair[key] = candidates[0]
        else:
            exact = [p for p in candidates if p.name == req_name]
            if len(exact) == 1:
                pair[key] = exact[0]
            else:
                raise SystemExit(
                    f"PF-CI-22: ambiguous matches for {req_name} beside {ssl_dir}: "
                    f"{sorted(p.name for p in candidates)}"
                )
    if missing:
        raise SystemExit(
            f"PF-CI-22: {ssl_path} imports {sorted(required_by_lower.values())}, "
            f"missing {sorted(missing)} beside {ssl_dir}"
        )
    return pair


def _apply_openssl_pair(
    entries: list[tuple[str, str, str]],
    pair: dict[str, Path],
) -> list[tuple[str, str, str]]:
    kept = [
        b
        for b in entries
        if not (_is_top_level(b[0]) and _normalize_dest(b[0]).lower() in pair)
    ]
    for path in pair.values():
        kept.append((path.name, str(path), "BINARY"))
    return kept


def pin_openssl_pair(
    binaries: Iterable[tuple[str, str, str]],
) -> list[tuple[str, str, str]]:
    """Return ``binaries`` with the exact OpenSSL pair imported by ``_ssl.pyd``.

    Each entry is ``(destination, source, kind)``. A list without top-level
    ``_ssl.pyd`` is returned unchanged. The exact ``libssl`` and ``libcrypto``
    filenames imported by ``_ssl.pyd`` (read from its PE import directory) must
    share the same suffix and both exist beside ``_ssl.pyd``, otherwise
    ``SystemExit`` (a half pair or mixed-suffix pair is rejected). Only top-level
    destinations carrying one of the pair's names (compared lower-cased) are
    replaced; a vendored ``pkg/libcrypto-3.dll`` is kept. Each pinned file keeps
    its on-disk file name as the destination.
    """
    entries = list(binaries)
    pair = _resolve_openssl_pair(entries)
    if pair is None:
        return entries
    return _apply_openssl_pair(entries, pair)


def pin_openssl_tocs(
    binaries: Iterable[tuple[str, str, str]],
    datas: Iterable[tuple[str, str, str]],
) -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str]]]:
    """Pin the OpenSSL pair in ``binaries`` and drop colliding top-level symlinks from ``datas``."""
    bin_entries = list(binaries)
    data_entries = list(datas)
    pair = _resolve_openssl_pair(bin_entries)
    if pair is None:
        return bin_entries, data_entries
    kept_bins = _apply_openssl_pair(bin_entries, pair)
    kept_datas = [
        d
        for d in data_entries
        if not (
            d[2] == "SYMLINK"
            and _is_top_level(d[0])
            and _normalize_dest(d[0]).lower() in pair
        )
    ]
    return kept_bins, kept_datas
