"""The plan's own settings as operations (#833, ADR-084): location, canvas size, ruler
guides, background images, seasons and the two permaculture switches.

Each was a direct setter or an in-place edit with no undo step before; each is now one
command (``core/plan_setup_commands.py``) pushed by exactly one operation that the GUI
handler and the MCP tool both call. A question a dialog asks (the location, the size, the
file to import, the season's folder) is a parameter; the dialogs stay in the GUI.

Rules of the module:

* Every refusal is checked before anything changes; a refused call leaves the plan and the
  undo stack as they were.
* ``create_season`` is the one operation that writes a file; it is declared not undoable.
* The satellite background (a network request) is not here (#834).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from PyQt6.QtCore import QCoreApplication, QRectF

from open_garden_planner.core.commands import CreateItemCommand, DeleteItemsCommand
from open_garden_planner.core.measurement_display import length_text
from open_garden_planner.core.operations import AGENT_CALL, OperationRefused, operation
from open_garden_planner.core.plan_io import (
    MAX_CANVAS_CM,
    MIN_CANVAS_CM,
    PlanValidationError,
    validate_canvas_size,
)
from open_garden_planner.core.plan_setup import (
    SEASON_YEAR_MAX,
    SEASON_YEAR_MIN,
    build_location,
    calibrated_scale_factor,
    check_image_path,
    check_number,
    guide_view,
    location_view,
    parse_guides,
    season_entries,
    suggest_season_path,
)
from open_garden_planner.core.plan_setup_commands import (
    ResizeCanvasCommand,
    SetBackgroundImageStateCommand,
    SetGuidesCommand,
    SetLocationCommand,
    SetSurroundingsCommand,
)
from open_garden_planner.core.surroundings import Surroundings

if TYPE_CHECKING:
    from open_garden_planner.core.commands import Command
    from open_garden_planner.ui.operations.context import OpContext

#: Why creating a season pushes no undo step.
SEASON_REASON = (
    "It writes a new plan file to disk and adds the link to the saved plan file; "
    "it does not change the open plan, and a file cannot be taken back with Ctrl+Z."
)


def _done(action: str, command: Command | None, details: dict[str, Any]) -> dict[str, Any]:
    """The result every write returns: what ran, the label of its ONE undo step, the facts."""
    return {
        "action": action,
        "undo_description": command.english_description if command is not None else None,
        "details": details,
    }


# --------------------------------------------------------------------------- location


@operation(domain="plan_setup", effect="read", gate="open")
def get_garden_location(ctx: OpContext) -> dict[str, Any]:
    """The plan's garden location, or ``None`` in ``location`` when none is set."""
    return {"location": location_view(ctx.project_manager.location)}


@operation(domain="plan_setup", effect="plan_write", gate="write_token")
def set_garden_location(
    ctx: OpContext,
    *,
    latitude: float,
    longitude: float,
    elevation_m: float | None = None,
    last_spring_frost: str | None = None,
    first_fall_frost: str | None = None,
    hardiness_zone: str | None = None,
    timezone: str | None = None,
    region: str | None = None,
    region_source: str | None = None,
) -> dict[str, Any]:
    """Store the garden location (File > Set Garden Location): ONE ``SetLocationCommand``.

    It REPLACES the whole location, as the dialog does: a value left out is not kept
    from the old one. The change goes through ``ProjectManager.set_location``, so the sun,
    the calendar and the tasks follow ``location_changed`` on execute and on undo.

    ``region`` and ``region_source`` are the additive plan-region keys (ADR-091,
    FR-PLANT-27): ``region`` is a known region id such as ``arizona_lower_desert`` and
    ``region_source`` is ``derived``, ``user`` or ``unset``. Leaving both out derives a
    region with a narrow coordinate match (never a USDA-zone guess); an explicit
    ``region_source="unset"`` stores no region and is not derived again on reopen.
    """
    pm = ctx.project_manager
    data = build_location(
        latitude=latitude,
        longitude=longitude,
        elevation_m=elevation_m,
        last_spring_frost=last_spring_frost,
        first_fall_frost=first_fall_frost,
        hardiness_zone=hardiness_zone,
        timezone=timezone,
        region=region,
        region_source=region_source,
        current=pm.location,
    )
    if data == pm.location:
        raise OperationRefused(
            "unchanged", "The garden location is already exactly that; nothing to change."
        )
    command = SetLocationCommand(pm, data)
    ctx.command_manager.execute(command)
    return _done("set_garden_location", command, {"location": location_view(pm.location)})


@operation(domain="plan_setup", effect="plan_write", gate="write_token")
def clear_garden_location(ctx: OpContext) -> dict[str, Any]:
    """Remove the garden location: ONE ``SetLocationCommand`` (undo brings it back)."""
    pm = ctx.project_manager
    if pm.location is None:
        raise OperationRefused(
            "no_location", "The plan has no garden location; nothing to clear."
        )
    command = SetLocationCommand(pm, None)
    ctx.command_manager.execute(command)
    return _done("clear_garden_location", command, {"location": None})


# --------------------------------------------------------------------------- north


@operation(domain="plan_setup", effect="read", gate="open")
def get_north_orientation(ctx: OpContext) -> dict[str, Any]:
    """The plan's north angle: where true north lies, degrees clockwise from plan-up."""
    return {"north_angle_deg": float(ctx.project_manager.north_angle_deg)}


@operation(domain="plan_setup", effect="plan_write", gate="write_token")
def set_north_orientation(ctx: OpContext, *, angle_deg: float) -> dict[str, Any]:
    """Set where true north lies on the plan (File > Set North Orientation): ONE
    ``SetPlanNorthCommand`` (#663, #826).

    ``angle_deg`` is clockwise from plan-up (0 = north is up); any finite number is taken
    and kept in ``[0, 360)`` by the ONE validity rule, ``normalize_north_angle``. The
    drawing is not rotated: the sun, the shade map, the 3D light and the PDF arrow follow
    ``north_angle_changed`` on execute and on undo (ADR-037 addendum, section 8.20).
    """
    from open_garden_planner.core.commands import SetPlanNorthCommand
    from open_garden_planner.core.plan_north import normalize_north_angle

    try:
        angle = normalize_north_angle(angle_deg)
    except ValueError:
        raise OperationRefused(
            "invalid_angle",
            f"angle_deg must be a finite number of degrees, not {angle_deg!r}.",
        ) from None
    pm = ctx.project_manager
    previous = float(pm.north_angle_deg)
    if angle == previous:
        raise OperationRefused(
            "unchanged", f"North already lies at {angle:g} degrees; nothing to change."
        )
    command = SetPlanNorthCommand(pm, angle)
    ctx.command_manager.execute(command)
    return {
        "action": "set_north_orientation",
        "undo_description": command.english_description,
        "north_angle_deg": float(pm.north_angle_deg),
        "previous_north_angle_deg": previous,
    }


@operation(domain="plan_setup", effect="read", gate="open")
def get_surroundings(ctx: OpContext) -> dict[str, Any]:
    value: Surroundings = ctx.scene.surroundings
    return value.to_dict()


@operation(domain="plan_setup", effect="plan_write", gate="write_token")
def set_surroundings(ctx: OpContext, *, kind: str, elevation_cm: float) -> dict[str, Any]:
    """Set both parts of the plan's surroundings in a single undo step."""
    try:
        value = Surroundings(kind, elevation_cm)
    except ValueError as exc:
        raise OperationRefused("invalid_surroundings", str(exc)) from None
    if value == ctx.scene.surroundings:
        raise OperationRefused("unchanged", "The surroundings are already set to those values.")
    command = SetSurroundingsCommand(ctx.scene, value)
    ctx.command_manager.execute(command)
    return _done("set_surroundings", command, value.to_dict())


# --------------------------------------------------------------------------- canvas size


@operation(domain="plan_setup", effect="plan_write", gate="write_token")
def set_canvas_size(ctx: OpContext, *, width_cm: float, height_cm: float) -> dict[str, Any]:
    """Resize the canvas (Edit > Canvas Size): ONE ``ResizeCanvasCommand``.

    Objects are not moved; those outside a smaller canvas stay where they are, as in the
    GUI. The limits are the shared canvas limits (``validate_canvas_size``).
    """
    scene = ctx.scene
    try:
        width, height = validate_canvas_size(width_cm, height_cm)
    except PlanValidationError as error:
        raise OperationRefused(
            "invalid_size",
            f"{error.field} is outside the canvas limits: each side must be a number "
            f"between {MIN_CANVAS_CM:g} to {MAX_CANVAS_CM:g} cm "
            f"({MIN_CANVAS_CM / 100:g} to {MAX_CANVAS_CM / 100:g} m).",
        ) from None
    if (width, height) == (scene.width_cm, scene.height_cm):
        raise OperationRefused(
            "unchanged", f"The canvas is already {width:g} x {height:g} cm; nothing to change."
        )
    command = ResizeCanvasCommand(scene, width, height)
    ctx.command_manager.execute(command)
    return _done(
        "set_canvas_size",
        command,
        {
            "width_cm": scene.width_cm,
            "height_cm": scene.height_cm,
            "previous_width_cm": command.old_size[0],
            "previous_height_cm": command.old_size[1],
        },
    )


# --------------------------------------------------------------------------- guides


def _current_guides(ctx: OpContext) -> list[dict[str, Any]]:
    return [guide_view(g.is_horizontal, g.position) for g in ctx.scene.guide_lines]


@operation(domain="plan_setup", effect="read", gate="open")
def list_guides(ctx: OpContext) -> dict[str, Any]:
    """Every ruler guide, in the order the plan holds them."""
    return {"guides": _current_guides(ctx)}


@operation(domain="plan_setup", effect="plan_write", gate="write_token")
def set_guides(
    ctx: OpContext, *, guides: list[dict[str, Any]], bounded: bool = True
) -> dict[str, Any]:
    """Replace ALL ruler guides: ONE ``SetGuidesCommand`` (an empty list removes them).

    The GUI calls it once when a drag, a drop on the ruler or the position prompt ends,
    so one gesture is one undo step. ``bounded=False`` (the GUI's call) lets a guide lie
    off the canvas, as a user may drag it; the agent's tool is always bounded.

    ``bounded`` is GUI-only: ``core.operations.GUI_ONLY_KWARGS`` lists it and gate G4 fails a
    tool that passes one.
    """
    scene = ctx.scene
    parsed = parse_guides(guides, scene.width_cm, scene.height_cm, bounded=bounded)
    current = [(g.is_horizontal, g.position) for g in scene.guide_lines]
    if parsed == current:
        raise OperationRefused(
            "unchanged", "The guides are already exactly that list; nothing to change."
        )
    command = SetGuidesCommand(scene, parsed)
    ctx.command_manager.execute(command)
    return _done("set_guides", command, {"guides": _current_guides(ctx)})


# --------------------------------------------------------------------------- background images


def _images(ctx: OpContext) -> list[Any]:
    """The plan's background images, bottom first (insertion order)."""
    from open_garden_planner.ui.canvas.items import BackgroundImageItem

    return [i for i in reversed(ctx.scene.items()) if isinstance(i, BackgroundImageItem)]


def _image_view(item: Any) -> dict[str, Any]:
    rect = item.mapRectToScene(QRectF(item.pixmap().rect()))
    width_cm, height_cm = item.image_size_cm()
    return {
        "image_id": str(item.image_id),
        "file_name": Path(item.image_path).name if item.image_path else "",
        "x_cm": rect.left(),
        "y_cm": rect.top(),
        "width_cm": width_cm,
        "height_cm": height_cm,
        "opacity": item.opacity,
        "locked": item.locked,
        "scale_factor": item.scale_factor,
        "geo_referenced": item.geo_metadata is not None,
        "missing_file": item.is_placeholder,
    }


def resolve_image(ctx: OpContext, image_id: str) -> Any:
    """The background image with this id, or an ``OperationRefused``."""
    try:
        wanted = UUID(str(image_id))
    except (ValueError, TypeError, AttributeError):
        raise OperationRefused(
            "invalid_id",
            f"Not a valid background image id: {image_id!r}. Use list_background_images for the ids.",
        ) from None
    for item in _images(ctx):
        if item.image_id == wanted:
            return item
    raise OperationRefused(
        "unknown_image",
        f"No background image with id {image_id}. Use list_background_images for the "
        "plan's images; one may have been removed.",
    )


@operation(domain="plan_setup", effect="read", gate="write_token")
def list_background_images(ctx: OpContext) -> dict[str, Any]:
    """Every background image with its position, size, opacity, lock and scale."""
    return {"images": [_image_view(i) for i in _images(ctx)]}


@operation(domain="plan_setup", effect="plan_write", gate="write_token", timeout_s=30.0)
def import_background_image(ctx: OpContext, *, file_path: str) -> dict[str, Any]:
    """Add an image file as a background, centred on the canvas: ONE ``CreateItemCommand``.

    File > Import Background Image's body; the file dialog stays in the GUI.
    """
    from open_garden_planner.services.agent.paths import PathRefused, resolve_plan_relative
    from open_garden_planner.ui.canvas.items import BackgroundImageItem

    # Resolve first: for an agent, a relative path with the plan on another computer is
    # refused before any folder is probed (#1175 review); the result is absolute.
    if isinstance(file_path, str) and file_path.strip():
        try:
            resolved = str(
                resolve_plan_relative(file_path.strip(), project_manager=ctx.project_manager)
            )
        except PathRefused as refused:
            raise OperationRefused(refused.code, str(refused)) from None
    else:
        resolved = file_path
    path = check_image_path(resolved, base_dir=None)
    try:
        item = BackgroundImageItem(str(path))
    except (ValueError, OSError) as error:
        # The item's own text says why (a size cap, an undecodable file); it is in the
        # user's language, so the GUI shows it as it is.
        raise OperationRefused("unreadable_image", f"The image could not be loaded: {error}") from error
    scene = ctx.scene
    centre = scene.canvas_rect.center()
    box = item.boundingRect()
    item.setPos(centre.x() - box.width() / 2, centre.y() - box.height() / 2)
    command = CreateItemCommand(
        scene,
        item,
        QCoreApplication.translate("Commands", "background image"),
        english_item_type="background image",
    )
    ctx.command_manager.execute(command)
    return _done("import_background_image", command, {"image": _image_view(item)})


@operation(domain="plan_setup", effect="plan_write", gate="write_token")
def set_background_image(
    ctx: OpContext,
    *,
    image_id: str,
    opacity: float | None = None,
    locked: bool | None = None,
) -> dict[str, Any]:
    """Change a background image's opacity and/or lock: ONE ``SetBackgroundImageStateCommand``."""
    item = resolve_image(ctx, image_id)
    if opacity is None and locked is None:
        raise OperationRefused(
            "nothing_to_change", "Give at least one of opacity (0 to 1) or locked (true or false)."
        )
    new_opacity: float | None = None
    if opacity is not None:
        new_opacity = check_number(opacity, "opacity")
        if not 0.0 <= new_opacity <= 1.0:
            raise OperationRefused(
                "opacity_out_of_range", f"opacity must be between 0.0 (invisible) and 1.0, got {new_opacity}."
            )
    if locked is not None and not isinstance(locked, bool):
        raise OperationRefused("invalid_locked", "locked must be true or false.")
    same_opacity = new_opacity is None or new_opacity == item.opacity
    same_lock = locked is None or locked == item.locked
    if same_opacity and same_lock:
        raise OperationRefused(
            "unchanged", "The image already has that opacity and lock state; nothing to change."
        )
    command = SetBackgroundImageStateCommand(item, opacity=new_opacity, locked=locked)
    ctx.command_manager.execute(command)
    return _done("set_background_image", command, {"image": _image_view(item)})


def background_image_move_command(
    ctx: OpContext, *, image_id: str, dx: float, dy: float
) -> tuple[Any, Any]:
    """Validate a background image move and build its ``MoveItemsCommand`` - NOT run.

    The one place the move's refusals and its command live: ``move_background_image`` runs
    the command alone, and a mouse drag of a MIXED selection (an image with objects, #1188)
    runs it inside the selection's one ``CompoundCommand``, so the image saves the same
    position by either route. Returns ``(image, command)``.
    """
    from PyQt6.QtCore import QPointF

    from open_garden_planner.core.commands import MoveItemsCommand

    dx = check_number(dx, "dx")
    dy = check_number(dy, "dy")
    item = resolve_image(ctx, image_id)
    if item.locked:
        raise OperationRefused(
            "locked",
            f"The background image {image_id} is locked, so it cannot be moved. Unlock it "
            "first with set_background_image(image_id, locked=False).",
        )
    if dx == 0.0 and dy == 0.0:
        raise OperationRefused(
            "unchanged", "dx and dy are both 0; pass a non-zero offset in centimetres."
        )
    return item, MoveItemsCommand([item], QPointF(dx, dy), delta_frame="scene")


@operation(domain="plan_setup", effect="plan_write", gate="write_token")
def move_background_image(
    ctx: OpContext, *, image_id: str, dx: float, dy: float
) -> dict[str, Any]:
    """Move a background image by ``(dx, dy)`` scene centimetres: ONE ``MoveItemsCommand``.

    The same frame and sign convention as ``move_objects``: a positive ``dx`` moves the
    image east, a positive ``dy`` moves it NORTH (CAD Y-up), so a negative ``dy`` moves it
    south. ``list_background_images`` reports the image's south-west corner as
    ``x_cm``/``y_cm``; after this call that corner is at ``(x_cm + dx, y_cm + dy)``.

    The image is NOT clamped to the canvas: the app's mouse drag and arrow keys leave a
    background image free to overhang the plan edge, and this matches them. One Ctrl+Z
    restores the old position exactly.

    Refuses an unknown or malformed id, a locked image (unlock it first with
    ``set_background_image(image_id, locked=False)``), a value that is not a finite
    number, and an offset of zero in both directions.
    """
    item, command = background_image_move_command(ctx, image_id=image_id, dx=dx, dy=dy)
    ctx.command_manager.execute(command)
    return _done("move_background_image", command, {"image": _image_view(item)})


@operation(domain="plan_setup", effect="plan_write", gate="write_token")
def calibrate_background_image(
    ctx: OpContext,
    *,
    image_id: str,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    real_distance_cm: float,
) -> dict[str, Any]:
    """Rescale an image so two points on it are ``real_distance_cm`` apart: ONE command.

    The points are scene positions (cm, y north). The image is scaled about its centre,
    as the calibration dialog does.
    """
    item = resolve_image(ctx, image_id)
    points = [check_number(v, name) for v, name in ((x1, "x1"), (y1, "y1"), (x2, "x2"), (y2, "y2"))]
    scene_distance = math.hypot(points[2] - points[0], points[3] - points[1])
    factor = calibrated_scale_factor(scene_distance, item.scale_factor, real_distance_cm)
    width_px, height_px = item.image_size_pixels()
    if not math.isfinite(max(width_px, height_px) / factor):
        raise OperationRefused(
            "invalid_distance", "These points and this distance give an image scale that cannot be used."
        )
    if math.isclose(factor, item.scale_factor, rel_tol=1e-9):
        raise OperationRefused(
            "unchanged", "The image already has that scale; nothing to change."
        )
    command = SetBackgroundImageStateCommand(item, scale_factor=factor)
    ctx.command_manager.execute(command)
    return _done("calibrate_background_image", command, {"image": _image_view(item)})


@operation(domain="plan_setup", effect="plan_write", gate="write_token")
def remove_background_image(ctx: OpContext, *, image_id: str) -> dict[str, Any]:
    """Take a background image off the canvas: ONE ``DeleteItemsCommand``."""
    item = resolve_image(ctx, image_id)
    scene = ctx.scene
    if scene.is_calibrating and getattr(scene, "_calibration_image", None) is item:
        scene.cancel_calibration()
    command = DeleteItemsCommand(scene, [item])
    ctx.command_manager.execute(command)
    return _done("remove_background_image", command, {"image_id": str(item.image_id)})


# --------------------------------------------------------------------------- seasons


def _check_agent_linked_seasons(pm: Any, current: Path | None) -> None:
    """Refuse an agent's season read/write when a linked season file is on another computer.

    ``season_entries`` checks ``exists()`` on every linked file, which would probe a
    remote share. The GUI may do that for a share its owner picked; an agent call may
    not (#1175 review). Text only: the paths are computed, never probed.
    """
    if not AGENT_CALL.get():
        return
    from open_garden_planner.services.agent.paths import PathRefused, check_agent_path

    for entry in pm.linked_seasons:
        text = entry.get("file") or ""
        if not text:
            continue
        path = Path(text)
        if current is not None and not path.is_absolute():
            path = current.parent / path
        try:
            check_agent_path(str(path))
        except PathRefused as refused:
            raise OperationRefused(refused.code, str(refused)) from None


def _same_path(a: Path, b: Path) -> bool:
    """Whether two paths name the same file (case and ``..`` as the system resolves them)."""
    if a.exists() and b.exists():
        return a.samefile(b)
    return a.resolve() == b.resolve()


def _season_overview(ctx: OpContext) -> dict[str, Any]:
    pm = ctx.project_manager
    current = pm.current_file
    return {
        "season_year": pm.season_year,
        "file_path": str(current) if current is not None else None,
        "seasons": season_entries(pm.season_year, pm.linked_seasons, current),
    }


@operation(domain="plan_setup", effect="read", gate="write_token")
def list_seasons(ctx: OpContext) -> dict[str, Any]:
    """This plan's season year and its linked seasons with their file paths."""
    pm = ctx.project_manager
    _check_agent_linked_seasons(pm, pm.current_file)
    return _season_overview(ctx)


@operation(domain="plan_setup", effect="file", gate="write_token",
           undo="not_undoable", reason=SEASON_REASON, timeout_s=30.0)
def create_season(
    ctx: OpContext,
    *,
    year: int,
    file_path: str | None = None,
    keep_plants: bool = False,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Write next season's plan file (File > Manage Seasons > Save as New Season).

    ``ProjectManager.create_new_season`` writes the new file from the plan as it is now
    (unsaved changes included) and rewrites the CURRENT file on disk to link the two. It
    opens nothing. ``overwrite`` is the GUI's: its save dialog has already asked the user.

    ``overwrite`` is GUI-only: ``core.operations.GUI_ONLY_KWARGS`` lists it and gate G4 fails
    a tool that passes one.
    """
    pm = ctx.project_manager
    if isinstance(year, bool) or not isinstance(year, int) or not SEASON_YEAR_MIN <= year <= SEASON_YEAR_MAX:
        raise OperationRefused(
            "year_out_of_range",
            f"year must be a whole number from {SEASON_YEAR_MIN} to {SEASON_YEAR_MAX}, got {year!r}.",
        )
    if not isinstance(keep_plants, bool):
        raise OperationRefused("invalid_keep_plants", "keep_plants must be true or false.")
    current = pm.current_file
    if current is None:
        raise OperationRefused(
            "plan_not_saved",
            "The plan has not been saved yet, and a season is linked to the saved plan file. "
            "Save it first with save_plan(file_path), then create the season.",
        )
    if AGENT_CALL.get():
        from open_garden_planner.services.agent.paths import PathRefused, check_agent_path

        # The source plan is rewritten with the new season link; an agent must not touch
        # it when the owner opened it on another computer (#1175 review).
        try:
            check_agent_path(str(current))
        except PathRefused as refused:
            raise OperationRefused(refused.code, str(refused)) from None
    if year == pm.season_year:
        raise OperationRefused(
            "year_exists",
            f"The open plan is the {year} season itself. Pick another year.",
        )
    if file_path is None:
        target = suggest_season_path(current, year)
        if AGENT_CALL.get():
            from open_garden_planner.services.agent.paths import PathRefused, check_agent_path

            # The suggested file is next to the saved plan: an agent must not write it
            # when the owner opened the plan on another computer (#1175 review).
            try:
                check_agent_path(str(target))
            except PathRefused as refused:
                raise OperationRefused(refused.code, str(refused)) from None
    elif not isinstance(file_path, str) or not file_path.strip():
        raise OperationRefused("no_file", "file_path is empty; leave it out to use the suggested name.")
    else:
        from open_garden_planner.services.agent.paths import PathRefused, resolve_plan_relative

        # The base folder every tool path has (the plan's), never the working folder.
        try:
            target = resolve_plan_relative(file_path.strip(), project_manager=pm)
        except PathRefused as refused:
            raise OperationRefused(refused.code, str(refused)) from None
    from open_garden_planner.services.agent.paths import PathRefused, with_forced_suffix

    # The writer forces .ogp; normalize the FINAL destination first, so the exists,
    # alias, current-plan and linked-file checks see the path that will be written.
    # bed.OGP must not pass the checks and then overwrite bed.ogp on a case-sensitive
    # filesystem (#1175 review).
    try:
        target = with_forced_suffix(target, ".ogp")
    except PathRefused as refused:
        raise OperationRefused(refused.code, str(refused)) from None
    _check_agent_linked_seasons(pm, current)
    if not target.parent.is_dir():
        raise OperationRefused("no_folder", f"The folder does not exist: {target.parent}")
    linked = [
        entry["file_path"]
        for entry in season_entries(pm.season_year, pm.linked_seasons, current)
        if entry["year"] == year and entry["file_path"]
    ]
    if linked and not any(_same_path(Path(path), target) for path in linked):
        # The link is keyed by year: a second file for a year the plan already links
        # would be written and never reachable. Writing that season's own
        # file again (the GUI's confirmed overwrite) is allowed.
        raise OperationRefused(
            "year_exists",
            f"The plan already links a {year} season in another file ({Path(linked[0]).name}; "
            "list_seasons shows it). Pick another year, or pass that file as file_path to "
            "write it again.",
        )
    if target.exists() and current.exists() and target.samefile(current):
        raise OperationRefused(
            "current_file",
            "That is the plan's own file; a season needs a different file. Pick another name.",
        )
    if target.exists() and not overwrite:
        raise OperationRefused(
            "file_exists", f"{target} already exists. Pick another file_path; nothing was written."
        )
    try:
        pm.create_new_season(ctx.scene, year, target, keep_plants)
    except Exception as error:  # a write or serialisation failure: reported, never raised into Qt
        raise OperationRefused("write_failed", f"The season file could not be written: {error}") from error
    details = {"year": year, "new_file_path": str(target.with_suffix(".ogp")), "keep_plants": keep_plants}
    details.update(_season_overview(ctx))
    return _done("create_season", None, details)


# --------------------------------------------------------------------------- permaculture


@operation(domain="plan_setup", effect="plan_write", gate="write_token")
def create_food_forest_layers(ctx: OpContext) -> dict[str, Any]:
    """Add the food-forest layer set (Layers panel button): ONE ``FoodForestLayersCommand``.

    Only layers the plan lacks are added, named in the user's language as the panel names
    them; a plan that has them all is refused.
    """
    from open_garden_planner.core.permaculture_commands import FoodForestLayersCommand
    from open_garden_planner.models.plant_data import PermacultureLayer
    from open_garden_planner.ui.widgets.trait_filters import trait_label

    command = FoodForestLayersCommand(
        ctx.scene, {v.value: trait_label(v.value) for v in PermacultureLayer}
    )
    if not command.added:
        raise OperationRefused(
            "no_new_layers", "The plan already has every food-forest layer; nothing to add."
        )
    ctx.command_manager.execute(command)
    return _done(
        "create_food_forest_layers",
        command,
        {"layer_ids": [str(layer.id) for layer in command.added],
         "layer_names": [layer.name for layer in command.added]},
    )


@operation(domain="plan_setup", effect="read", gate="open")
def get_permaculture_auto_assign(ctx: OpContext) -> dict[str, Any]:
    """Read whether automatic food-forest layer assignment is enabled (#1141)."""
    return {"enabled": bool(ctx.project_manager.auto_assign_permaculture_layers)}


@operation(domain="plan_setup", effect="plan_write", gate="write_token")
def set_permaculture_auto_assign(ctx: OpContext, *, enabled: bool) -> dict[str, Any]:
    """Switch automatic food-forest layer assignment on or off: ONE ``AutoAssignPermacultureCommand``."""
    from open_garden_planner.core.permaculture_commands import AutoAssignPermacultureCommand

    pm = ctx.project_manager
    if not isinstance(enabled, bool):
        raise OperationRefused("invalid_enabled", "enabled must be true or false.")
    if enabled == pm.auto_assign_permaculture_layers:
        state = "on" if enabled else "off"
        raise OperationRefused(
            "unchanged", f"Automatic food-forest layer assignment is already {state}; nothing to change."
        )
    command = AutoAssignPermacultureCommand(pm, enabled)
    ctx.command_manager.execute(command)
    return _done("set_permaculture_auto_assign", command, {"enabled": enabled})


# --------------------------------------------------------------------------- GUI texts

#: The refusal codes a GUI handler of this module can meet and shows (the others are
#: reached only by an agent: the dialogs have already checked what they can).
GUI_CODES = frozenset({
    "invalid_size", "unsupported_image_type", "no_such_file", "not_a_file", "unreadable_image",
    "invalid_distance", "same_points", "current_file", "no_folder", "write_failed",
    "year_out_of_range", "unknown_image", "locked", "invalid_number", "year_exists",
    "invalid_angle", "invalid_surroundings",
})


def refusal_messages() -> dict[str, str]:
    """The translated status text for each refusal code a GUI handler of this module meets."""
    return {
        "invalid_surroundings": QCoreApplication.translate(
            "PlanSetup", "Choose a surface and a valid elevation."
        ),
        "invalid_size": QCoreApplication.translate(
            "PlanSetup", "The canvas size must be between {low} and {high}"
        ).format(low=length_text(MIN_CANVAS_CM), high=length_text(MAX_CANVAS_CM)),
        "unsupported_image_type": QCoreApplication.translate(
            "PlanSetup", "Use a PNG, JPG, TIFF or BMP image"
        ),
        "no_such_file": QCoreApplication.translate("PlanSetup", "The file no longer exists"),
        "not_a_file": QCoreApplication.translate("PlanSetup", "That is not a file"),
        "unreadable_image": QCoreApplication.translate("PlanSetup", "The image could not be loaded"),
        "invalid_distance": QCoreApplication.translate("PlanSetup", "Distance must be positive"),
        "invalid_number": QCoreApplication.translate("PlanSetup", "The value is not a usable number"),
        "invalid_angle": QCoreApplication.translate("PlanSetup", "The value is not a usable number"),
        "unknown_image": QCoreApplication.translate("PlanSetup", "The image is no longer in the plan"),
        "locked": QCoreApplication.translate(
            "PlanSetup", "The image is locked; unlock it before moving it"
        ),
        "same_points": QCoreApplication.translate("PlanSetup", "Pick two different points"),
        "current_file": QCoreApplication.translate(
            "PlanSetup", "A season needs its own file; choose a different name"
        ),
        "no_folder": QCoreApplication.translate("PlanSetup", "The folder does not exist"),
        "write_failed": QCoreApplication.translate("PlanSetup", "The season file could not be written"),
        "year_out_of_range": QCoreApplication.translate(
            "PlanSetup", "The season year must be between {low} and {high}"
        ).format(low=SEASON_YEAR_MIN, high=SEASON_YEAR_MAX),
        "year_exists": QCoreApplication.translate(
            "PlanSetup", "This plan is, or already links, a season of that year in another file"
        ),
    }
