"""Hostile-file and merge tests for the ``.ogplib`` library archive (#767)."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from open_garden_planner.core.operations import OperationRefused
from open_garden_planner.models.plant_data import PlantSpeciesData
from open_garden_planner.models.plant_lists import PlantList
from open_garden_planner.models.seed_inventory import SeedPacket
from open_garden_planner.services import library_transfer
from open_garden_planner.services.companion_planting_service import (
    BENEFICIAL,
    CompanionPlantingService,
    CompanionRelationship,
)
from open_garden_planner.services.guild_library import GuildLibrary
from open_garden_planner.services.library_transfer import (
    FORMAT_NAME,
    FORMAT_VERSION,
    MANIFEST_FILENAME,
    STORE_FILENAMES,
    LibraryArchiveError,
    build_library_archive,
    read_library_archive,
)
from open_garden_planner.ui.operations import guilds as guilds_ops
from open_garden_planner.ui.operations import libraries as ops
from open_garden_planner.ui.operations.context import OpContext
from tests.library_helpers import Libraries, library_context, make_libraries


def _valid_bytes() -> bytes:
    packet = SeedPacket(id="seed-1", species_name="Tomato", quantity=10.0)
    plants = {
        "plant-1": PlantSpeciesData(
            scientific_name="Thymus vulgaris", common_name="Thyme", data_source="custom",
            source_id="plant-1",
        )
    }
    data, _counts = build_library_archive(
        plants=plants,
        packets=[packet],
        rules=[],
        guild_templates=[],
        plan_templates={},
        plant_lists=[PlantList(id="favorites", name="Favorites")],
        app_version="1.9.9",
    )
    return data


def _rewrite(
    source: bytes,
    *,
    changes: dict[str, bytes | None] | None = None,
    extra: list[tuple[str, bytes]] | None = None,
    duplicate: list[tuple[str, bytes]] | None = None,
) -> bytes:
    changes = changes or {}
    with zipfile.ZipFile(io.BytesIO(source), "r") as zin:
        items = [(info.filename, zin.read(info.filename)) for info in zin.infolist()]
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in items:
            if name in changes:
                replacement = changes[name]
                if replacement is None:
                    continue
                zout.writestr(name, replacement)
            else:
                zout.writestr(name, data)
        for name, data in (duplicate or []):
            zout.writestr(name, data)
        for name, data in (extra or []):
            zout.writestr(name, data)
    return output.getvalue()


def _write_archive(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


def _refused_archive(tmp_path: Path, data: bytes) -> LibraryArchiveError:
    path = _write_archive(tmp_path / "bad.ogplib", data)
    with pytest.raises(LibraryArchiveError) as caught:
        read_library_archive(path)
    return caught.value


def test_valid_archive_round_trips_and_manifest_has_format_version_version_and_counts(
    tmp_path: Path,
) -> None:
    path = _write_archive(tmp_path / "library.ogplib", _valid_bytes())
    archive = read_library_archive(path)
    assert archive.manifest["format"] == FORMAT_NAME
    assert archive.manifest["format_version"] == FORMAT_VERSION
    assert archive.manifest["app_version"] == "1.9.9"
    assert archive.counts() == {
        "custom_plants": 1, "seed_inventory": 1, "companion_rules": 0,
        "guild_templates": 0, "plan_templates": 0, "plant_lists": 1,
    }
    assert archive.manifest["counts"] == archive.counts()
    assert archive.custom_plants["plant-1"].common_name == "Thyme"
    assert archive.seed_packets[0].species_name == "Tomato"
    with zipfile.ZipFile(path) as zf:
        assert set(zf.namelist()) == {MANIFEST_FILENAME, *STORE_FILENAMES.values()}


@pytest.mark.parametrize(
    "bad_name",
    ["../evil.json", "nested/../../evil.json", "/etc/evil.json", "C:/evil.json", "a\\b.json"],
)
def test_path_traversal_and_absolute_entry_names_are_rejected(tmp_path: Path, bad_name: str) -> None:
    error = _refused_archive(tmp_path, _rewrite(_valid_bytes(), extra=[(bad_name, b"{}")]))
    assert error.code == "library_invalid"
    assert not (tmp_path / "evil.json").exists()
    assert not (tmp_path.parent / "evil.json").exists()


@pytest.mark.filterwarnings("ignore:Duplicate name:UserWarning")
def test_duplicate_entry_names_are_rejected(tmp_path: Path) -> None:
    error = _refused_archive(
        tmp_path, _rewrite(_valid_bytes(), duplicate=[(MANIFEST_FILENAME, b"{}")])
    )
    assert error.code == "library_invalid"
    assert "duplicate" in str(error).lower()


def test_directory_entry_is_rejected(tmp_path: Path) -> None:
    error = _refused_archive(tmp_path, _rewrite(_valid_bytes(), extra=[("sub/", b"")]))
    assert error.code == "library_invalid"


def test_encrypted_entry_flag_is_rejected(tmp_path: Path) -> None:
    source = bytearray(_valid_bytes())
    # Set the encryption bit in every central-directory header (PK\x01\x02, flag at +8).
    position = 0
    found = False
    while True:
        index = source.find(b"PK\x01\x02", position)
        if index < 0:
            break
        source[index + 8] |= 0x01
        found = True
        position = index + 4
    assert found
    error = _refused_archive(tmp_path, bytes(source))
    assert error.code == "library_invalid"
    assert "encrypt" in str(error).lower()


def test_unexpected_and_missing_entries_are_rejected(tmp_path: Path) -> None:
    extra = _refused_archive(tmp_path, _rewrite(_valid_bytes(), extra=[("notes.txt", b"x")]))
    assert extra.code == "library_invalid"
    missing = _refused_archive(
        tmp_path, _rewrite(_valid_bytes(), changes={STORE_FILENAMES["seed_inventory"]: None})
    )
    assert missing.code == "library_invalid"


def test_oversized_archive_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = _valid_bytes()
    monkeypatch.setattr(library_transfer, "MAX_ARCHIVE_BYTES", 10)
    error = _refused_archive(tmp_path, data)
    assert error.code == "library_too_large"


def test_too_many_entries_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(library_transfer, "MAX_ENTRY_COUNT", 3)
    error = _refused_archive(tmp_path, _valid_bytes())
    assert error.code == "library_too_large"


def test_oversized_member_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(library_transfer, "MAX_ENTRY_BYTES", 50)
    error = _refused_archive(tmp_path, _valid_bytes())
    assert error.code == "library_too_large"


def test_malformed_json_is_rejected(tmp_path: Path) -> None:
    bad = _rewrite(
        _valid_bytes(),
        changes={STORE_FILENAMES["custom_plants"]: b"{not json"},
    )
    error = _refused_archive(tmp_path, bad)
    assert error.code == "library_invalid"


def test_non_finite_json_and_duplicate_json_keys_are_rejected(tmp_path: Path) -> None:
    bad_number = _rewrite(
        _valid_bytes(),
        changes={STORE_FILENAMES["seed_inventory"]: b'[{"id":"s","quantity":NaN}]'},
    )
    assert _refused_archive(tmp_path, bad_number).code == "library_invalid"
    dup_keys = (
        b'{"format":"' + FORMAT_NAME.encode() + b'","format_version":1,'
        b'"format_version":1,"app_version":"1","counts":{'
        b'"custom_plants":1,"seed_inventory":1,"companion_rules":0,'
        b'"guild_templates":0,"plan_templates":0,"plant_lists":1}}'
    )
    bad = _rewrite(_valid_bytes(), changes={MANIFEST_FILENAME: dup_keys})
    assert _refused_archive(tmp_path, bad).code == "library_invalid"


def test_wrong_format_version_is_rejected(tmp_path: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(_valid_bytes())) as zf:
        manifest = json.loads(zf.read(MANIFEST_FILENAME))
    manifest["format_version"] = 99
    bad = _rewrite(
        _valid_bytes(), changes={MANIFEST_FILENAME: json.dumps(manifest).encode("utf-8")}
    )
    error = _refused_archive(tmp_path, bad)
    assert error.code == "library_unsupported_version"


def test_manifest_counts_must_match_the_contents(tmp_path: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(_valid_bytes())) as zf:
        manifest = json.loads(zf.read(MANIFEST_FILENAME))
    manifest["counts"]["seed_inventory"] = 99
    bad = _rewrite(
        _valid_bytes(), changes={MANIFEST_FILENAME: json.dumps(manifest).encode("utf-8")}
    )
    assert _refused_archive(tmp_path, bad).code == "library_invalid"


@pytest.mark.parametrize(
    ("store", "document"),
    [
        ("custom_plants", {"version": "1.0", "plants": {"x": {"common_name": "No science"}}}),
        ("seed_inventory", {"not": "a list"}),
        ("seed_inventory", [{"id": "s", "quantity": "many"}]),
        ("custom_plants", {"version": "1.0", "plants": []}),
        ("plant_lists", {"lists": [{"id": "l", "entries": [{"id": "e", "note": 5}]}]}),
        ("plan_templates", {"templates": [{"name": "../evil.ogp", "plan": {}}]}),
        ("plant_lists", {"lists": {"id": "not a list"}}),
    ],
)
def test_every_store_json_is_validated_against_its_loader(
    tmp_path: Path, store: str, document: Any
) -> None:
    bad = _rewrite(
        _valid_bytes(),
        changes={STORE_FILENAMES[store]: json.dumps(document).encode("utf-8")},
    )
    assert _refused_archive(tmp_path, bad).code == "library_invalid"


def test_guild_template_document_is_validated(tmp_path: Path) -> None:
    bad = _rewrite(
        _valid_bytes(),
        changes={
            STORE_FILENAMES["guild_templates"]: json.dumps(
                {"templates": [{"id": "../bad"}]}
            ).encode("utf-8")
        },
    )
    assert _refused_archive(tmp_path, bad).code == "library_invalid"


@pytest.mark.parametrize("reserved", ["CON", "nul", "COM1", "LPT9.txt"])
def test_guild_template_ids_cannot_be_reserved_windows_names(
    tmp_path: Path, reserved: str
) -> None:
    guild = {**_simple_guild(), "id": reserved}
    bad = _rewrite(
        _valid_bytes(),
        changes={
            STORE_FILENAMES["guild_templates"]: json.dumps(
                {"templates": [guild]}
            ).encode("utf-8")
        },
    )
    assert _refused_archive(tmp_path, bad).code == "library_invalid"


# ------------------------------------------------------------------ operations


def _context(libs: Libraries) -> OpContext:
    companion = CompanionPlantingService()
    return library_context(
        libs,
        _project_manager=SimpleNamespace(current_file=None),
        _companion_service=companion,
    )


def _plain_context(libs: Libraries) -> OpContext:
    """An OpContext without an injected guild library, as the app builds it."""
    return OpContext(
        SimpleNamespace(
            plant_list_store=libs.plant_lists,
            seed_inventory=libs.seeds,
            plant_library=libs.plants,
            _project_manager=SimpleNamespace(current_file=None),
            _companion_service=CompanionPlantingService(),
        )
    )


def _simple_guild() -> dict[str, Any]:
    return {
        "id": "scenario-guild", "version": 1, "name": "Scenario guild",
        "centre": "function:nitrogen_fixer", "roles": [], "license": "CC0",
        "attribution": "test",
    }


def _make_library_with_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Libraries, OpContext]:
    libs = make_libraries(tmp_path / "data", monkeypatch)
    libs.plants.add_plant(
        PlantSpeciesData(
            scientific_name="Thymus vulgaris", common_name="Thyme",
            max_height_cm=30.0,
        )
    )
    packet = SeedPacket(id="packet-1", species_name="Tomato", quantity=25.0)
    libs.seeds.add(packet)
    libs.seeds.save()
    libs.plant_lists.create_list("Summer")
    list_id = libs.plant_lists.all_lists()[1].id
    libs.plant_lists.add_entry(
        list_id,
        PlantSpeciesData(scientific_name="Solanum lycopersicum", common_name="Tomato"),
        note="sunny",
    )
    libs.plant_lists.toggle_favorite(
        PlantSpeciesData(scientific_name="Ocimum basilicum", common_name="Basil")
    )
    guild = GuildLibrary(user_dir=libs.root / "guilds")
    guild.save(library_transfer.GuildTemplate.from_dict(_simple_guild()))
    templates = libs.root / "templates"
    templates.mkdir()
    (templates / "my template.ogp").write_text(
        json.dumps({"version": "1.4", "objects": []}), encoding="utf-8"
    )
    ctx = _context(libs)
    ctx.companion_service.add_custom_rule(
        CompanionRelationship(
            plant_a="apple", plant_b="chive", type=BENEFICIAL, reason="Chives help apple"
        )
    )
    return libs, ctx


@pytest.mark.guard
def test_export_and_import_merge_by_id_and_second_import_is_all_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_libs, source_ctx = _make_library_with_entries(tmp_path / "source", monkeypatch)
    archive_path = tmp_path / "backup.ogplib"
    exported = ops.export_library(source_ctx, file_path=str(archive_path))
    assert exported["format"] == "ogplib"
    assert exported["file_path"] == str(archive_path)
    assert exported["counts"] == {
        "custom_plants": 1, "seed_inventory": 1, "companion_rules": 1,
        "guild_templates": 1, "plan_templates": 1, "plant_lists": 2,
    }
    assert archive_path.is_file()

    target_libs = make_libraries(tmp_path / "target", monkeypatch)
    target_ctx = _context(target_libs)
    imported = ops.import_library(target_ctx, file_path=str(archive_path))

    assert imported["added"] == {
        "custom_plants": 1, "seed_inventory": 1, "companion_rules": 1,
        "guild_templates": 1, "plan_templates": 1, "plant_lists": 1,
    }
    assert imported["skipped"] == {
        "custom_plants": 0, "seed_inventory": 0, "companion_rules": 0,
        "guild_templates": 0, "plan_templates": 0, "plant_lists": 1,
    }
    assert imported["total_added"] == 6
    assert any(p.common_name == "Thyme" for _, p in target_libs.plants.get_all_plants())
    assert target_libs.seeds.get("packet-1").species_name == "Tomato"
    assert any(r.plant_a == "apple" and r.plant_b == "chive"
               for r in target_ctx.companion_service.get_custom_rules())
    assert "scenario-guild" in target_ctx.guild_library().user_paths
    assert (target_libs.root / "templates" / "my template.ogp").is_file()
    assert target_libs.plant_lists.is_favorite("Ocimum basilicum")
    solanum = PlantSpeciesData(scientific_name="Solanum lycopersicum", common_name="Tomato")
    assert target_libs.plant_lists.is_favorite(solanum) is False  # not exported as favorite
    assert any(pl.name == "Summer" for pl in target_libs.plant_lists.all_lists())

    before = {
        path.relative_to(target_libs.root).as_posix(): path.read_bytes()
        for path in target_libs.root.rglob("*") if path.is_file()
    }
    again = ops.import_library(target_ctx, file_path=str(archive_path))
    assert again["total_added"] == 0
    assert again["added"] == dict.fromkeys(exported["counts"], 0)
    assert again["skipped"] == exported["counts"]
    after = {
        path.relative_to(target_libs.root).as_posix(): path.read_bytes()
        for path in target_libs.root.rglob("*") if path.is_file()
    }
    assert after == before


def test_a_repeat_import_never_asks_to_create_the_templates_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Adding nothing writes nothing, even when the templates folder is unwritable (#767)."""
    source_libs, source_ctx = _make_library_with_entries(tmp_path / "source", monkeypatch)
    archive_path = tmp_path / "backup.ogplib"
    ops.export_library(source_ctx, file_path=str(archive_path))

    target_libs = make_libraries(tmp_path / "target", monkeypatch)
    target_ctx = _context(target_libs)
    first = ops.import_library(target_ctx, file_path=str(archive_path))
    assert first["added"]["plan_templates"] == 1

    from open_garden_planner.services import example_library

    monkeypatch.setattr(
        example_library,
        "ensure_user_templates_dir",
        lambda: pytest.fail("a no-op import must not create the templates folder"),
    )
    again = ops.import_library(target_ctx, file_path=str(archive_path))
    assert again["total_added"] == 0
    assert again["skipped"]["plan_templates"] == 1


def test_a_no_op_import_does_not_create_a_blocked_guilds_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The app path builds GuildLibrary() per call; a skip-only import must not mkdir (#767)."""
    libs = make_libraries(tmp_path / "target", monkeypatch)
    ctx = _plain_context(libs)
    data, _ = build_library_archive(
        plants={
            "plant-new": PlantSpeciesData(
                scientific_name="Mentha spicata", common_name="Spearmint",
                data_source="custom", source_id="plant-new",
            )
        },
        packets=[SeedPacket(id="seed-new", species_name="Tomato", quantity=5.0)],
        rules=[],
        guild_templates=[],
        plan_templates={},
        plant_lists=[],
        app_version="1.0.0",
    )
    path = _write_archive(tmp_path / "no-guilds.ogplib", data)
    first = ops.import_library(ctx, file_path=str(path))
    assert first["total_added"] == 2

    blocker = tmp_path / "blocked"
    blocker.write_text("x", encoding="utf-8")
    blocked = blocker / "library"
    monkeypatch.setattr(
        "open_garden_planner.models.storage_paths.get_library_dir", lambda: blocked
    )
    before = libs.state()
    again = ops.import_library(ctx, file_path=str(path))
    assert again["total_added"] == 0
    assert again["skipped"]["custom_plants"] == 1
    assert again["skipped"]["seed_inventory"] == 1
    assert libs.state() == before
    assert not blocked.exists()


def test_missing_and_blocked_library_folders_do_not_break_guild_reads_or_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    libs = make_libraries(tmp_path / "data", monkeypatch)
    ctx = _plain_context(libs)
    missing = tmp_path / "fresh-library"
    monkeypatch.setattr(
        "open_garden_planner.models.storage_paths.get_library_dir", lambda: missing
    )
    listed = guilds_ops.list_guild_templates(ctx)
    assert listed["templates"] and listed["errors"] == []
    fresh = tmp_path / "fresh.ogplib"
    exported = ops.export_library(ctx, file_path=str(fresh))
    assert exported["counts"]["guild_templates"] == 0 and fresh.is_file()
    assert not missing.exists()

    blocker = tmp_path / "blocked"
    blocker.write_text("x", encoding="utf-8")
    blocked = blocker / "library"
    monkeypatch.setattr(
        "open_garden_planner.models.storage_paths.get_library_dir", lambda: blocked
    )
    assert guilds_ops.list_guild_templates(ctx)["templates"]
    second = tmp_path / "blocked.ogplib"
    assert ops.export_library(ctx, file_path=str(second))["counts"]["guild_templates"] == 0
    assert not blocked.exists()


def test_import_validates_the_whole_file_before_writing_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    libs = make_libraries(tmp_path / "data", monkeypatch)
    ctx = _context(libs)
    # Valid new custom plant in one store, corrupt seed inventory in another.
    valid_plants = {
        "plant-new": PlantSpeciesData(
            scientific_name="Mentha spicata", common_name="Spearmint", data_source="custom",
            source_id="plant-new",
        )
    }
    data, _ = build_library_archive(
        plants=valid_plants,
        packets=[],
        rules=[],
        guild_templates=[],
        plan_templates={},
        plant_lists=[],
        app_version="1.0.0",
    )
    broken = _rewrite(
        data, changes={STORE_FILENAMES["seed_inventory"]: b"[{bad"}
    )
    path = _write_archive(tmp_path / "broken.ogplib", broken)
    before = libs.state()
    with pytest.raises(OperationRefused) as caught:
        ops.import_library(ctx, file_path=str(path))
    assert caught.value.code == "library_invalid"
    assert libs.state() == before
    assert libs.plants.get_plant("plant-new") is None


def test_strings_in_the_archive_are_plain_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    libs = make_libraries(tmp_path / "data", monkeypatch)
    ctx = _context(libs)
    hostile_name = '<script>alert("x")</script> ../../outside'
    data, _ = build_library_archive(
        plants={
            "plant-1": PlantSpeciesData(
                scientific_name="Solanum test", common_name=hostile_name,
                description="$(rm -rf /)", data_source="custom", source_id="plant-1",
            )
        },
        packets=[],
        rules=[],
        guild_templates=[],
        plan_templates={},
        plant_lists=[],
        app_version="1.0.0",
    )
    path = _write_archive(tmp_path / "data.ogplib", data)
    ops.import_library(ctx, file_path=str(path))
    plant = libs.plants.get_plant("plant-1")
    assert plant is not None
    assert plant.common_name == hostile_name
    assert plant.description == "$(rm -rf /)"
    assert not (tmp_path / "outside").exists()


def test_export_write_failure_is_refused_with_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    libs = make_libraries(tmp_path / "data", monkeypatch)
    ctx = _context(libs)

    def fail(*_args: Any, **_kwargs: Any) -> dict[str, int]:
        raise PermissionError("Controlled Folder Access")

    monkeypatch.setattr(library_transfer, "write_library_archive", fail)
    with pytest.raises(OperationRefused) as caught:
        ops.export_library(ctx, file_path=str(tmp_path / "out.ogplib"))
    assert caught.value.code == "write_failed"
    assert isinstance(caught.value.__cause__, PermissionError)


def test_export_does_not_create_a_templates_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    libs = make_libraries(tmp_path / "data", monkeypatch)
    ctx = _context(libs)
    archive = tmp_path / "empty.ogplib"
    exported = ops.export_library(ctx, file_path=str(archive))
    assert exported["counts"]["plan_templates"] == 0
    assert not (libs.root / "templates").exists(), "export must not mkdir the library"
    assert archive.is_file()


def test_import_refreshes_earlier_stores_when_a_later_store_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    libs = make_libraries(tmp_path / "data", monkeypatch)
    ctx = _context(libs)
    data, _ = build_library_archive(
        plants={
            "plant-new": PlantSpeciesData(
                scientific_name="Mentha spicata", common_name="Spearmint",
                data_source="custom", source_id="plant-new",
            )
        },
        packets=[SeedPacket(id="seed-new", species_name="Tomato", quantity=5.0)],
        rules=[], guild_templates=[], plan_templates={}, plant_lists=[],
        app_version="1.0.0",
    )
    path = _write_archive(tmp_path / "partial.ogplib", data)
    calls: list[str] = []
    monkeypatch.setattr(ctx, "refresh_seed_inventory", lambda: calls.append("seeds"))
    monkeypatch.setattr(ctx, "refresh_custom_plants", lambda: calls.append("plants"))
    monkeypatch.setattr(ctx, "refresh_companion_panel", lambda: calls.append("companion"))

    def fail(*_args: Any, **_kwargs: Any) -> tuple[int, int]:
        raise OSError("disk full")

    monkeypatch.setattr(ops, "_merge_plant_lists", fail)
    with pytest.raises(OperationRefused) as refused:
        ops.import_library(ctx, file_path=str(path))
    assert refused.value.code == "write_failed"
    assert set(calls) == {"seeds", "plants", "companion"}
    # The earlier stores that validated and wrote stay applied and visible.
    assert libs.plants.get_plant("plant-new") is not None
    assert libs.seeds.get("seed-new") is not None


def test_export_bad_parent_and_import_missing_file_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    libs = make_libraries(tmp_path / "data", monkeypatch)
    ctx = _context(libs)
    with pytest.raises(OperationRefused) as bad_path:
        ops.export_library(ctx, file_path=str(tmp_path / "nope" / "out.ogplib"))
    assert bad_path.value.code == "bad_path"
    with pytest.raises(OperationRefused) as missing:
        ops.import_library(ctx, file_path=str(tmp_path / "missing.ogplib"))
    assert missing.value.code == "no_such_file"
    with pytest.raises(OperationRefused) as blank:
        ops.import_library(ctx, file_path="   ")
    assert blank.value.code == "path_required"
    not_zip = tmp_path / "notzip.ogplib"
    not_zip.write_text("hello", encoding="utf-8")
    with pytest.raises(OperationRefused) as not_library:
        ops.import_library(ctx, file_path=str(not_zip))
    assert not_library.value.code == "not_a_library"
