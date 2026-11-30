"""Parity scenarios: files and the document (``agent_api/tools/files.py``).

Every path is inside the test's own ``tmp_path`` (``bag["files"]``). ``new_plan`` and
``open_plan`` replace the document and reset the undo stack; the four file writers
write a file and push nothing. All six are declared ``not_undoable``, which the
harness asserts (no command pushed); the checks prove the effect.
"""

from __future__ import annotations

from pathlib import Path

from tests.parity.harness import Harness, Result
from tests.parity.scenario import Bag, Refusal, Scenario
from tests.parity.scenarios._common import plant, rectangle


def _dirty(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)


def _garden(h: Harness, bag: Bag) -> None:
    rectangle(h, bag)
    plant(h, bag, x=900.0, y=900.0)


def _saved_then_dirty(h: Harness, bag: Bag) -> None:
    path = Path(bag["files"]) / "saved.ogp"
    rectangle(h, bag)
    h.setup("save_plan", {"file_path": str(path)})
    bag["saved"] = str(path)
    h.setup("new_plan", {"force": True})
    rectangle(h, bag, "other", x=1200.0, y=1200.0)


def _path(name: str) -> object:
    return lambda bag: {"file_path": str(Path(bag["files"]) / name)}


def _written(name: str) -> object:
    def check(h: Harness, bag: Bag, result: Result) -> None:
        path = Path(bag["files"]) / name
        assert path.is_file() and path.stat().st_size > 0, path

    return check


def _check_new(h: Harness, bag: Bag, result: Result) -> None:
    assert h.depth() == 0 and h.plan()["objects"] == []
    assert result.value()["was_dirty"] is True


def _check_open(h: Harness, bag: Bag, result: Result) -> None:
    ids = {obj["item_id"] for obj in h.plan()["objects"]}
    assert bag["rect"] in ids and bag["other"] not in ids
    assert h.depth() == 0


#: A file in a directory that does not exist: every file writer refuses it, and
#: creates nothing (no directory, no file).
NO_DIR = "no-such-directory/plan"
NO_PARENT = "Parent directory does not exist: "

SCENARIOS: dict[str, Scenario] = {
    "save_plan": Scenario(
        setup=_garden,
        call=_path("plan.ogp"),
        check=_written("plan.ogp"),
        refusals=(
            Refusal({}, "No file is currently open — pass file_path", setup=_dirty,
                    redo=True),
        ),
    ),
    "export_pdf": Scenario(
        setup=_garden,
        call=lambda bag: {"file_path": str(Path(bag["files"]) / "plan.pdf"), "paper_size": "A4"},
        check=_written("plan.pdf"),
        refusals=(Refusal(_path(f"{NO_DIR}.pdf"), NO_PARENT, setup=_garden),),
    ),
    "export_dxf": Scenario(
        setup=_garden,
        call=_path("plan.dxf"),
        check=_written("plan.dxf"),
        refusals=(Refusal(_path(f"{NO_DIR}.dxf"), NO_PARENT, setup=_garden),),
    ),
    "export_csv": Scenario(
        setup=_garden,
        call=lambda bag: {
            "kind": "shopping_list", "file_path": str(Path(bag["files"]) / "list.csv")
        },
        check=_written("list.csv"),
        refusals=(
            Refusal(
                lambda bag: {
                    "kind": "shopping_list", "file_path": str(Path(bag["files"]) / f"{NO_DIR}.csv")
                },
                NO_PARENT,
                setup=_garden,
            ),
        ),
    ),
    "new_plan": Scenario(
        setup=_dirty,
        call={"force": True},
        check=_check_new,
        refusals=(
            Refusal({}, "The open plan has unsaved changes. Re-run with force=true", setup=_dirty),
            Refusal({"force": True, "width_cm": 10.0}, "Invalid plan value (canvas): width_cm"),
        ),
    ),
    "open_plan": Scenario(
        setup=_saved_then_dirty,
        call=lambda bag: {"file_path": bag["saved"], "force": True},
        check=_check_open,
        refusals=(
            Refusal(lambda bag: {"file_path": bag["saved"]}, "The open plan has unsaved changes. Re-run with force=true"),
            Refusal(
                lambda bag: {"file_path": str(Path(bag["files"]) / "absent.ogp"), "force": True},
                "No such plan file: ",
            ),
        ),
    ),
}
