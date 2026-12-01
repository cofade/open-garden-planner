"""Fixtures of the parity scenarios (G5).

The network actions (#834) run against fake services in every parity test, and no test
may reach for a host other than this computer: the guard records every attempt and
fails the test that made one. Loopback stays open for the MCP client and server.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from tests.network_fakes import block_internet, install_fake_services


@pytest.fixture(autouse=True)
def _fake_network_services(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[None]:
    guard = block_internet(monkeypatch)
    monkeypatch.delenv("OGP_GOOGLE_MAPS_KEY", raising=False)
    cache = tmp_path_factory.mktemp("companion_cache")
    install_fake_services(monkeypatch, cache_dir=cache)
    yield
    assert guard.attempts == [], f"a parity scenario reached for the network: {guard.attempts}"
