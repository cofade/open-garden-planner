"""Agent API shapes for the File menu's tools: pictures, DXF, printing, templates and
the recent list (#823, ADR-084).

Like ``schema.py`` these are a contract for agents, decoupled from the ``.ogp`` format.
Field descriptions are English on purpose (agents read them). Each tool has its own
result model: a field added to ``ExportResult`` would change the published output
schema of every tool that returns it.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ImageExportResult(BaseModel):
    """Result of ``export_png`` and ``export_svg``."""

    file_path: str = Field(description="Absolute path of the file written.")
    format: Literal["png", "svg"] = Field(description="File format written.")
    width_px: int | None = Field(
        default=None, description="PNG only: the picture's width in pixels. Null for an SVG."
    )
    height_px: int | None = Field(
        default=None, description="PNG only: the picture's height in pixels. Null for an SVG."
    )
    dpi: int | None = Field(default=None, description="PNG only: the resolution used.")
    output_width_cm: float = Field(
        description="The width of the picture on paper, in centimetres; the height follows "
        "the plan's aspect ratio."
    )


class DxfLayerList(BaseModel):
    """Result of ``list_dxf_layers``."""

    file_path: str = Field(description="Absolute path of the DXF file that was read.")
    layers: list[str] = Field(
        description="The names of the layers that hold at least one entity, sorted."
    )


class DxfImportSummary(BaseModel):
    """Result of ``import_dxf``."""

    file_path: str = Field(description="Absolute path of the DXF file that was read.")
    created_count: int = Field(description="How many objects were added to the plan.")
    item_ids: list[str] = Field(description="The stable ids of the objects that were added.")
    layers_created: list[str] = Field(
        description="Names of the plan layers the import created because the plan had no "
        "layer of that name. One undo removes them with the objects."
    )
    skipped_count: int = Field(
        description="Entities that were not imported (a type the importer does not read, "
        "or a degenerate shape)."
    )
    skipped_types: list[str] = Field(description="The DXF types of the skipped entities.")
    undo_description: str = Field(description="The label of the ONE undo step the call pushed.")


class PrinterEntry(BaseModel):
    """One printer the system offers."""

    name: str = Field(description="The name to pass to print_plan as printer_name.")
    is_default: bool = Field(description="True for the system's default printer.")
    description: str = Field(default="", description="The printer's own description, if any.")


class PrinterList(BaseModel):
    """Result of ``list_printers``."""

    printers: list[PrinterEntry] = Field(description="Every printer the system offers.")
    default_printer: str | None = Field(
        description="The default printer's name; null when the system has none."
    )


class PrintResult(BaseModel):
    """Result of ``print_plan``."""

    printer_name: str = Field(description="The printer the job was sent to.")
    scale_denominator: int = Field(
        description="0 for fit to page, otherwise N for a 1:N scale."
    )
    page_count: int = Field(description="How many sheets the job holds.")
    include_grid: bool = Field(description="Whether the grid was printed.")
    include_labels: bool = Field(description="Whether the object labels were printed.")
    include_legend: bool = Field(description="Whether the footer (name, scale, date) was printed.")


class PlanTemplate(BaseModel):
    """One bundled example or personal template."""

    name: str = Field(description="The display name.")
    kind: Literal["example", "user"] = Field(
        description="'example' ships with the app; 'user' is the owner's own template."
    )
    path: str = Field(description="Absolute path of the .ogp file: what new_plan_from_template takes.")
    description: str = Field(default="", description="What the plan shows (examples only).")
    tags: list[str] = Field(default_factory=list, description="Search tags (examples only).")


class PlanTemplateList(BaseModel):
    """Result of ``list_plan_templates``."""

    templates: list[PlanTemplate] = Field(description="Bundled examples first, then personal templates.")


class RecentPlan(BaseModel):
    """One entry of the recent list."""

    file_path: str = Field(description="The path as the list stores it.")
    name: str = Field(description="The file name without its extension.")
    exists: bool = Field(description="False when the file is gone (open_plan would fail).")


class RecentPlanList(BaseModel):
    """Result of ``list_recent_plans``."""

    plans: list[RecentPlan] = Field(description="Most recent first.")


class RecentPlansCleared(BaseModel):
    """Result of ``clear_recent_plans``."""

    cleared_count: int = Field(description="How many entries the list held.")
