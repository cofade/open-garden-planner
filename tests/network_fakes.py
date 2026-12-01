"""Fake online services for the network actions' tests (#834).

Tests never reach the network. This module gives them:

* :func:`block_internet`: every connection to a host that is not this computer fails
  and is recorded (loopback stays open: the Agent API's MCP client and server use it).
  A test asserts ``guard.attempts == []`` at the end, so a test that ever opened a real
  socket fails;
* :func:`install_fake_services`: deterministic stand-ins for the provider clients'
  network methods (Trefle, Perenual, Permapeople) and for the one function that
  downloads a Google Maps tile (``google_maps_service.fetch_image``), so the app's own
  logic above them (the manager's fallback chain, the mosaic, the crop) still runs;
* :func:`configure_keys`: recognisable fake keys in the settings, so a test can prove
  the keys appear in no result, error text or log line.
"""

from __future__ import annotations

import socket
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

#: A key no result, error text or log line may ever show.
FAKE_KEY = "OGP-FAKE-KEY-834-never-show-me"
FAKE_SECRET = "OGP-FAKE-SECRET-834-never-show-me"

_LOOPBACK = {"127.0.0.1", "localhost", "::1", None, ""}


@dataclass
class InternetGuard:
    """What :func:`block_internet` refused."""

    attempts: list[str] = field(default_factory=list)


def _host_of(address: Any) -> Any:
    if isinstance(address, tuple) and address:
        return address[0]
    return address


def block_internet(monkeypatch: pytest.MonkeyPatch) -> InternetGuard:
    """Refuse (and record) every connection that would leave this computer."""
    guard = InternetGuard()
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo
    real_create_connection = socket.create_connection

    def check(host: Any) -> None:
        text = host.decode() if isinstance(host, bytes) else host
        if text not in _LOOPBACK:
            guard.attempts.append(str(text))
            raise OSError(f"tests never use the network (tried {text!r})")

    def connect(self: socket.socket, address: Any) -> Any:
        if self.family in (socket.AF_INET, socket.AF_INET6):
            check(_host_of(address))
        return real_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> Any:
        if self.family in (socket.AF_INET, socket.AF_INET6):
            check(_host_of(address))
        return real_connect_ex(self, address)

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        check(host)
        return real_getaddrinfo(host, *args, **kwargs)

    def create_connection(address: Any, *args: Any, **kwargs: Any) -> Any:
        check(_host_of(address))
        return real_create_connection(address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket, "create_connection", create_connection)
    return guard


def configure_keys(
    *,
    trefle: bool = True,
    perenual: bool = False,
    permapeople: bool = True,
    google: bool = True,
) -> None:
    """Put the fake key into the settings for each named service; clear the others."""
    from open_garden_planner.app.settings import get_settings

    settings = get_settings()
    settings.trefle_api_token = FAKE_KEY if trefle else ""
    settings.perenual_api_key = FAKE_KEY if perenual else ""
    settings.permapeople_key_id = FAKE_KEY if permapeople else ""
    settings.permapeople_key_secret = FAKE_SECRET if permapeople else ""
    settings.google_maps_api_key = FAKE_KEY if google else ""


@dataclass
class FakeServices:
    """The stand-ins' behaviour and what they were asked. Tests change the fields."""

    trefle_results: list[dict[str, Any]] = field(default_factory=lambda: [
        {"source_id": "101", "scientific_name": "Malus domestica", "common_name": "Apple",
         "family": "Rosaceae", "max_spread_cm": 600.0, "max_height_cm": 800.0},
        {"source_id": "102", "scientific_name": "Malus sylvestris", "common_name": "Crab apple",
         "family": "Rosaceae"},
    ])
    #: Raised by every Trefle request when set (an exception instance).
    trefle_error: BaseException | None = None
    companions: list[dict[str, Any]] = field(default_factory=lambda: [
        {"plant_a": "Malus domestica", "plant_b": "Allium schoenoprasum",
         "type": "beneficial", "reason": "", "source": "permapeople"},
        {"plant_a": "Malus domestica", "plant_b": "Juglans nigra",
         "type": "antagonistic", "reason": "", "source": "permapeople"},
    ])
    #: Permapeople knows no plant of the searched name when False.
    permapeople_knows_plant: bool = True
    #: Set by a test to hold a fetch until it is released (a slow provider).
    gate: threading.Event | None = None
    #: Raised by every tile download when set.
    tile_error: BaseException | None = None
    calls: list[str] = field(default_factory=list)

    def wait(self) -> None:
        if self.gate is not None:
            self.gate.wait(30)


def _record(source: str, data: dict[str, Any]) -> Any:
    from open_garden_planner.models.plant_data import PlantSpeciesData

    return PlantSpeciesData(
        scientific_name=data["scientific_name"],
        common_name=data.get("common_name", ""),
        family=data.get("family", ""),
        max_height_cm=data.get("max_height_cm"),
        max_spread_cm=data.get("max_spread_cm"),
        data_source=source,
        source_id=str(data["source_id"]),
    )


def install_fake_services(
    monkeypatch: pytest.MonkeyPatch, cache_dir: Path | None = None
) -> FakeServices:
    """Replace the network methods of the provider clients and the tile download."""
    from PIL import Image

    from open_garden_planner.services import companion_cache, google_maps_service
    from open_garden_planner.services.plant_api.base import PlantAPIError
    from open_garden_planner.services.plant_api.perenual_client import PerenualClient
    from open_garden_planner.services.plant_api.permapeople_client import PermapeopleClient
    from open_garden_planner.services.plant_api.trefle_client import TrefleClient

    fake = FakeServices()

    def trefle_search(self: Any, query: str, limit: int = 10) -> list[Any]:
        fake.calls.append(f"trefle.search:{query}")
        fake.wait()
        if fake.trefle_error is not None:
            raise fake.trefle_error
        return [_record("trefle", r) for r in fake.trefle_results][:limit]

    def trefle_get(self: Any, plant_id: str) -> Any:
        fake.calls.append(f"trefle.get:{plant_id}")
        fake.wait()
        if fake.trefle_error is not None:
            raise fake.trefle_error
        for row in fake.trefle_results:
            if str(row["source_id"]) == plant_id:
                return _record("trefle", row)
        raise PlantAPIError(f"Trefle has no plant {plant_id}")

    def perenual_search(self: Any, query: str, limit: int = 10) -> list[Any]:
        fake.calls.append(f"perenual.search:{query}")
        return []

    def permapeople_search(self: Any, query: str, limit: int = 10) -> list[Any]:
        fake.calls.append(f"permapeople.search:{query}")
        fake.wait()
        if not fake.permapeople_knows_plant:
            return []
        return [_record("permapeople", {"source_id": "pp-7", "scientific_name": query})]

    def permapeople_companions(self: Any, plant_id: str) -> list[dict[str, Any]]:
        fake.calls.append(f"permapeople.companions:{plant_id}")
        fake.wait()
        return [dict(c) for c in fake.companions]

    def fetch_image(url: str, **kwargs: Any) -> Any:
        fake.calls.append("google.tile")
        fake.wait()
        if fake.tile_error is not None:
            raise fake.tile_error
        edge = int(kwargs.get("max_edge") or 1280)
        return Image.new("RGB", (edge, edge), (40, 120, 40))

    monkeypatch.setattr(TrefleClient, "search", trefle_search)
    monkeypatch.setattr(TrefleClient, "get_by_id", trefle_get)
    monkeypatch.setattr(PerenualClient, "search", perenual_search)
    monkeypatch.setattr(PermapeopleClient, "search", permapeople_search)
    monkeypatch.setattr(PermapeopleClient, "get_companions", permapeople_companions)
    monkeypatch.setattr(google_maps_service, "fetch_image", fetch_image)
    if cache_dir is not None:
        monkeypatch.setattr(companion_cache, "get_cache_dir", lambda: cache_dir)
        monkeypatch.setattr(companion_cache, "_memory_cache", None)
    return fake


#: A small area (about 30 m x 20 m near Berlin), inside every limit.
SMALL_AREA = {"north": 52.52018, "west": 13.40490, "south": 52.52000, "east": 13.40534}
