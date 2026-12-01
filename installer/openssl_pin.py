"""Pin the OpenSSL pair beside ``_ssl.pyd`` into the frozen bundle (PF-CI-22).

A build started from a shell that has another program's OpenSSL on ``PATH``
(Git for Windows puts ``mingw64/bin`` there) can end up bundling that program's
same-named ``libssl``/``libcrypto`` pair next to a ``_ssl.pyd`` built for a
different OpenSSL release. ``import ssl`` then dies in the frozen exe with
``0xc0000139`` (entry point not found). The route by which the stray pair enters
the bundle's file list is not identified (likely another binary resolving the
DLL from ``PATH``, the first entry winning); this helper makes the route
irrelevant by bundling the pair that sits beside ``_ssl.pyd``.

``installer/ogp.spec`` imports this module the same way it imports
``build_environment``, and ``tests/unit/test_packaging_metadata.py`` imports it
and parses the spec to pin the call site.
"""

from __future__ import annotations

import re
from pathlib import Path

_PAIR = re.compile(r"lib(ssl|crypto)-3.*\.dll", re.IGNORECASE)


def _is_top_level(dest: str) -> bool:
    return "/" not in dest and "\\" not in dest


def pin_openssl_pair(binaries):  # type: ignore[no-untyped-def]
    """Return ``binaries`` with the OpenSSL pair beside ``_ssl.pyd`` bundled.

    Each entry is ``(destination, source, kind)``. A list without ``_ssl.pyd`` is
    returned unchanged. Beside ``_ssl.pyd`` both a ``libssl`` and a ``libcrypto``
    must exist, otherwise ``SystemExit`` (a half pair would leave the bundle
    without one of them). Only top-level destinations carrying one of the pair's
    names (compared lower-cased) are replaced; a vendored ``pkg/libcrypto-3.dll``
    is kept. The pair keeps its on-disk file name as the destination.
    """
    ssl_dir = None
    for dest, src, _kind in binaries:
        if Path(dest).name == "_ssl.pyd":
            ssl_dir = Path(src).parent
            break
    if ssl_dir is None:
        return binaries
    pair = {p.name.lower(): p for p in ssl_dir.iterdir() if _PAIR.fullmatch(p.name)}
    halves = {m.group(1).lower() for name in pair if (m := _PAIR.fullmatch(name))}
    if halves != {"ssl", "crypto"}:
        raise SystemExit(
            f"PF-CI-22: need both libssl and libcrypto beside {ssl_dir}, found {sorted(pair)}"
        )
    kept = [b for b in binaries if not (_is_top_level(b[0]) and b[0].lower() in pair)]
    for path in pair.values():
        kept.append((path.name, str(path), "BINARY"))
    return kept
