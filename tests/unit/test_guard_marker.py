"""Every test that walks the repository carries the ``guard`` marker (#1054, ADR-085).

A guard test reads the files of the repository (source, tests, documents,
workflows) and fails when a rule is broken; it does not run product code. Before
a push, the developer runs ``pytest tests/ -m "guard and not perf"`` beside the
tests that ``scripts/affected_tests.py`` selects, so a guard the marker misses
would run only on CI.

The scan parses each ``tests/**/test_*.py`` file. A test walks when its body, its
decorators or a fixture it requests - followed through the module's own
functions, methods and module-level names - calls ``rglob``, ``os.walk``, a
``glob`` over a repository folder, or runs ``git ls-files``. It also walks when
it calls a helper that walks (a function of a ``scripts/``, ``installer/`` or
``tests/`` module, such as ``scripts.check_skill_citations.check_repo``) or names
a walking script's file (a subprocess), unless it takes ``tmp_path``: then the
helper walks a temporary tree. Each walking test needs the marker: on the
module (``pytestmark``), on its class or on the test itself. A file that only
walks a ``tmp_path`` tree itself is in ``NOT_A_GUARD``.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.guard

ROOT = Path(__file__).resolve().parents[2]

#: Walking tests that are not guards: ``file::test`` (or a whole ``file``) -> reason.
#: Exact: a key whose test or file no longer walks fails ``test_the_exemptions_are_exact``.
NOT_A_GUARD: dict[str, str] = {
    # Whole files: render-tier product tests (skipped without OGP_RENDER3D).
    "tests/integration/test_view3d_default_render.py": (
        "render-tier product tests; the workspace-gate helper they call reads its own run's log"),
    "tests/integration/test_view3d_workspace_render.py": (
        "render-tier product tests; the workspace-gate helper they call reads its own run's log"),
    # Single tests: each walks only a tree it planted.
    # These hand a walking helper (a script's `check`, `main`, `run`) a tmp_path tree.
    "tests/integration/test_distribution_inventory_pipeline.py::test_pipeline_generates_and_verifies_a_bundle": "hands the helper a tmp_path tree",
    "tests/integration/test_distribution_inventory_pipeline.py::test_pipeline_fails_closed_on_lock_drift": "hands the helper a tmp_path tree",
    "tests/integration/test_distribution_inventory_pipeline.py::test_pipeline_records_the_version_it_was_told": "hands the helper a tmp_path tree",
    "tests/integration/test_msix_packaging.py::test_dry_run_stages_a_complete_package_layout": "hands the helper a tmp_path tree",
    "tests/integration/test_msix_packaging.py::test_makeappx_packs_the_stage_and_the_package_reads_back": "hands the helper a tmp_path tree",
    "tests/unit/test_affected_tests.py::test_the_cli_prints_json_and_exits_zero_also_for_full": "hands the helper a tmp_path tree",
    "tests/unit/test_affected_tests.py::test_the_report_names_the_kind_of_full": "hands the helper a tmp_path tree",
    "tests/unit/test_affected_tests.py::test_a_usage_error_exits_non_zero": "hands the helper a tmp_path tree",
    "tests/unit/test_agent_context_sync.py::test_soft_context_budget_and_nested_reference_parity": "hands the helper a tmp_path tree",
    "tests/unit/test_agent_context_sync.py::test_the_doc_budget_counts_the_bytes_on_disk": "hands the helper a tmp_path tree",
    "tests/unit/test_agent_context_sync.py::test_detects_missing_skill_entrypoint_and_doc_budget": "hands the helper a tmp_path tree",
    "tests/unit/test_agent_context_sync.py::test_detects_skill_content_drift_and_stale_alias": "hands the helper a tmp_path tree",
    "tests/unit/test_agent_context_sync.py::test_detects_invalid_native_agent_files": "hands the helper a tmp_path tree",
    "tests/unit/test_audit_metrics.py::test_metrics_snapshot_offline": "hands the helper a tmp_path tree",
    "tests/unit/test_build_msix.py::test_mapping_file_puts_the_bundle_under_app_and_the_stage_at_the_root": "hands the helper a tmp_path tree",
    "tests/unit/test_build_msix.py::test_mapping_file_ships_one_pri_and_no_split_resource_packs": "hands the helper a tmp_path tree",
    "tests/unit/test_build_msix.py::test_stage_writes_manifest_and_every_logo_the_manifest_references": "hands the helper a tmp_path tree",
    "tests/unit/test_build_msix.py::test_generated_logo_has_the_pixel_size_its_name_claims": "hands the helper a tmp_path tree",
    "tests/unit/test_build_msix.py::test_build_refuses_a_missing_bundle": "hands the helper a tmp_path tree",
    "tests/unit/test_build_msix.py::test_a_dry_run_never_consults_the_sdk": "hands the helper a tmp_path tree",
    "tests/unit/test_build_msix.py::test_verify_package_rejects_a_container_without_the_app": "hands the helper a tmp_path tree",
    "tests/unit/test_build_msix.py::test_find_sdk_tool_prefers_the_explicit_override": "hands the helper a tmp_path tree",
    "tests/unit/test_build_msix.py::test_find_sdk_tool_refuses_an_override_that_lacks_the_tool": "hands the helper a tmp_path tree",
    "tests/unit/test_build_msix.py::test_find_sdk_tool_picks_the_newest_windows_kit": "hands the helper a tmp_path tree",
    "tests/unit/test_build_msix.py::test_find_sdk_tool_reports_absence_instead_of_guessing": "hands the helper a tmp_path tree",
    "tests/unit/test_build_msix.py::test_test_signing_runs_windows_powershell_without_the_inherited_module_path": "hands the helper a tmp_path tree",
    "tests/unit/test_constraint_mutation_replay.py::test_control_timeout_saves_report_and_returns_failure": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_describe_fails_closed_without_any_license": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_license_sentinels_fail_closed": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_a_sentinel_with_real_license_text_reports_no_spdx_id": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_sbom_uses_name_for_non_spdx_license_strings": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_sbom_uses_expression_for_compound_spdx": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_qt_runtime_wheels_get_a_verified_spdx_id": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_unknown_license_token_is_emitted_as_a_name_not_an_id": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_generate_then_check_passes_on_a_fixture": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_check_detects_a_wrong_app_version": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_check_detects_a_hand_edited_notices_file": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_check_reports_bundle_environment_drift": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_check_validates_versions_against_the_lock": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_missing_bundle_fails": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_vendored_versions_are_tied_to_the_locked_containing_wheel": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_declared_license_file_must_exist": "hands the helper a tmp_path tree",
    "tests/unit/test_distribution_inventory.py::test_declared_license_file_with_unusual_name_reaches_notices": "hands the helper a tmp_path tree",
    "tests/unit/test_download_stats.py::test_unusable_api_answers_are_refused_and_write_nothing": "hands the helper a tmp_path tree",
    "tests/unit/test_download_stats.py::test_a_listing_without_tracked_assets_is_an_error_not_a_green_run": "hands the helper a tmp_path tree",
    "tests/unit/test_download_stats.py::test_a_listing_that_lost_most_assets_is_refused": "hands the helper a tmp_path tree",
    "tests/unit/test_download_stats.py::test_accept_shrink_records_a_pruned_listing_and_recovers_the_lockout": "hands the helper a tmp_path tree",
    "tests/unit/test_download_stats.py::test_unreadable_inputs_end_in_exit_2_not_a_traceback": "hands the helper a tmp_path tree",
    "tests/unit/test_download_stats.py::test_main_hands_the_environment_token_to_the_fetcher": "hands the helper a tmp_path tree",
    "tests/unit/test_download_stats.py::test_files_are_split_per_month": "hands the helper a tmp_path tree",
    "tests/unit/test_download_stats.py::test_daily_csv_has_an_empty_value_for_the_baseline": "hands the helper a tmp_path tree",
    "tests/unit/test_download_stats.py::test_a_damaged_snapshot_file_is_an_error_not_an_empty_history": "hands the helper a tmp_path tree",
    "tests/unit/test_download_stats.py::test_cli_dry_run_from_a_file_and_the_exit_code_contract": "hands the helper a tmp_path tree",
    "tests/unit/test_download_stats_report.py::test_migration_uses_earliest_stored_snapshot_not_new_api_counters": "hands the helper a tmp_path tree",
    "tests/unit/test_download_stats_report.py::test_malformed_seed_is_an_exit_code_not_a_traceback": "hands the helper a tmp_path tree",
    "tests/unit/test_gate_commands.py::TestCheckNoSecrets.test_catches_real_credential": "hands the helper a tmp_path tree",
    "tests/unit/test_gate_commands.py::TestCheckNoSecrets.test_does_not_flag_identifier_noise": "hands the helper a tmp_path tree",
    "tests/unit/test_run_render_tier.py::test_a_dry_run_prints_the_phases_and_takes_no_lock": "hands the helper a tmp_path tree",
    "tests/unit/test_run_render_tier.py::test_a_live_lock_exits_with_code_2": "hands the helper a tmp_path tree",
    "tests/unit/test_run_render_tier.py::test_an_empty_or_all_skipped_phase_fails_the_run": "hands the helper a tmp_path tree",
    "tests/unit/test_run_render_tier.py::test_each_phase_has_its_own_environment_and_report": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_detects_nonexistent_adr": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_detects_nonexistent_adr_in_the_middle_of_a_slash_list": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_real_adr_passes": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_an_adr_file_without_its_h1_does_not_count": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_the_generated_index_is_not_an_adr_source": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_detects_nonexistent_fr": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_family_names_resolve_against_the_prefixes": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_upper_case_placeholders_are_not_families": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_fr_references_are_checked_across_docs_but_not_the_generated_index": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_a_misspelt_family_is_reported": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_an_old_chapter_number_no_longer_resolves": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_real_fr_ids_pass": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_file_line_citation_to_deleted_file_fails": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_file_line_citation_without_a_symbol_span_is_rejected": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_file_line_citation_resolves_outside_src": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_file_line_citation_with_generic_symbol_needs_matching_literal": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_file_line_citation_literal_must_be_NEAR_the_symbol_not_just_in_window": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_file_line_citation_extracts_call_name_not_receiver": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_file_line_citation_with_drifted_line_but_surviving_symbol_passes": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_file_line_citation_whose_symbol_is_gone_fails": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_file_line_citation_past_end_of_file_fails": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_symbol_span_must_stay_on_the_same_line_as_the_citation": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_multiline_citation_requires_symbol_near_every_cited_line": "hands the helper a tmp_path tree",
    "tests/unit/test_skill_citations.py::test_seventy_six_line_drift_with_correct_symbol_is_rejected": "hands the helper a tmp_path tree",
    "tests/integration/test_download_stats_report.py::test_saved_snapshot_to_static_site_and_rebuild": "walks the tmp_path site it builds",
    "tests/integration/test_scene3d_plants.py::test_the_measuring_script_keeps_out_of_the_owner_s_stores": "walks tmp_path profile folders",
    "tests/integration/test_translation_gate.py::test_real_cli_refuses_incomplete_third_locale_without_writes": "walks a tmp_path copy of the project",
    "tests/integration/test_wiki_publication.py::test_check_is_offline_and_read_only": "walks a tmp_path source repository",
    "tests/integration/test_wiki_publication.py::test_missing_canonical_section_fails_before_output": "walks a tmp_path source repository",
    "tests/integration/test_wiki_publication.py::test_output_cannot_overwrite_source_or_directory": "walks a tmp_path source repository",
    "tests/integration/test_wiki_publication.py::test_published_comparison_reports_changes_and_never_writes": "walks a tmp_path source repository",
    "tests/integration/test_wiki_publication.py::test_render_is_deterministic_preserves_other_files_and_tracks_source": "walks a tmp_path source repository",
    "tests/unit/test_download_stats.py::test_a_rerun_with_the_same_answer_changes_no_byte": "walks tmp_path output",
    "tests/unit/test_download_stats.py::test_a_snapshot_older_than_the_latest_stored_one_is_refused": "walks tmp_path output",
    "tests/unit/test_download_stats_report.py::test_a_same_date_rerun_freezes_seed_before_replacing_snapshot": "walks tmp_path output",
    "tests/unit/test_frozen_inventory.py::test_hook_owner_outside_required_closure_is_included": "walks tmp_path wheels",
    "tests/unit/test_frozen_inventory.py::test_non_pyz_inputs_also_select_their_wheel_owner": "walks tmp_path wheels",
    "tests/unit/test_frozen_inventory.py::test_uninstalled_required_wheel_refuses_build": "walks tmp_path wheels",
    "tests/unit/test_frozen_inventory.py::test_unowned_collected_wheel_file_refuses_build": "walks tmp_path wheels",
    "tests/unit/test_frozen_inventory.py::test_vendored_record_precedes_container_and_preserves_both_versions": "walks tmp_path wheels",
    "tests/integration/test_script_isolation.py::test_a_script_run_as_a_script_reaches_none_of_the_users_stores": (
        "runs each script with a tmp_path home and walks that home"),
}
#: Folders whose modules a test calls as helpers: their walks count for the test.
HELPER_FOLDERS = ("scripts", "tests", "installer")


#: File names and folders a document read names: a repository-rooted read of one
#: of these is a guard (``test_docs_truth.py`` reads a fixed list of documents).
DOCUMENT = re.compile(r"(\.(md|ya?ml|toml)$)|(^|/)(docs|\.github|\.claude|\.agents|\.codex)(/|$)")


def _repository_receiver(node: ast.AST) -> bool:
    """A module constant (``ROOT``, ``DOCS``) or ``Path("literal")`` in the receiver."""
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and child.id.isupper() and len(child.id) > 1:
            return True
        if (isinstance(child, ast.Call) and getattr(child.func, "id", "") == "Path"
                and child.args and isinstance(child.args[0], ast.Constant)):
            return True
    return False


def _is_walk(node: ast.AST) -> bool:
    """``rglob``, ``os.walk``, ``git ls-files``, or a ``glob``/``iterdir`` over a
    repository folder.

    A ``glob`` counts when its pattern recurses (``**``) or its receiver is
    repository-rooted (a module constant such as ``ROOT``, ``DOCS``, ``WORKFLOWS``,
    or ``Path("docs")``); ``iterdir`` counts with such a receiver. A ``tmp_path``
    glob does not.
    """
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "rglob":
            return True
        if isinstance(func, ast.Attribute) and func.attr == "walk" and (
                isinstance(func.value, ast.Name) and func.value.id == "os"):
            return True
        if isinstance(func, ast.Attribute) and func.attr in {"glob", "iglob"}:
            recursive = any(isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                            and "**" in arg.value for arg in node.args)
            return recursive or _repository_receiver(func.value)
        if isinstance(func, ast.Attribute) and func.attr == "iterdir":
            return _repository_receiver(func.value)
    return isinstance(node, ast.Constant) and node.value == "ls-files"


def _is_read(node: ast.AST) -> bool:
    """A repository-rooted file read: ``(ROOT / name).read_text()``, ``open(ROOT / x)``."""
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr in {"read_text", "read_bytes", "open"}:
        return _repository_receiver(func.value)
    if isinstance(func, ast.Name) and func.id == "open" and node.args:
        return _repository_receiver(node.args[0])
    return False


def _names_document(node: ast.AST) -> bool:
    return any(isinstance(c, ast.Constant) and isinstance(c.value, str)
               and DOCUMENT.search(c.value) for c in ast.walk(node))


def _is_guard_mark(node: ast.expr) -> bool:
    """``pytest.mark.guard`` itself (or called): not a mark inside ``pytest.param``."""
    if isinstance(node, ast.Call):
        node = node.func
    return (isinstance(node, ast.Attribute) and node.attr == "guard"
            and isinstance(node.value, ast.Attribute) and node.value.attr == "mark")


def _has_guard(decorators: list[ast.expr]) -> bool:
    return any(_is_guard_mark(decorator) for decorator in decorators)


def _pytestmark_guard(body: list[ast.stmt]) -> bool:
    """``pytestmark = pytest.mark.guard`` or a list/tuple that holds it."""
    for node in body:
        targets = node.targets if isinstance(node, ast.Assign) else (
            [node.target] if isinstance(node, ast.AnnAssign) else [])
        if any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in targets):
            value = node.value
            marks = value.elts if isinstance(value, ast.List | ast.Tuple) else [value]
            if any(mark is not None and _is_guard_mark(mark) for mark in marks):
                return True
    return False


def _module_of(rel: str) -> str:
    parts = rel.removesuffix(".py").split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _bindings(tree: ast.Module, module: str) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """Names imported at any depth: ``name -> (module, attribute)`` and ``alias -> module``."""
    names: dict[str, tuple[str, str]] = {}
    modules: dict[str, str] = {}
    package = module.split(".")[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    modules[alias.asname] = alias.name
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                kept = package[: len(package) - (node.level - 1)]
                base = ".".join([*kept, *([base] if base else [])])
            for alias in node.names:
                bound = alias.asname or alias.name
                names[bound] = (base, alias.name)
                modules.setdefault(bound, f"{base}.{alias.name}")
    return names, modules


def _definitions(tree: ast.Module) -> tuple[dict[str, ast.AST], list[ast.AST]]:
    """Top-level functions, classes, methods (``Class.method``) and assigned names;
    then the other statements of the module body."""
    found: dict[str, ast.AST] = {}
    loose: list[ast.AST] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            found[node.name] = node
            if isinstance(node, ast.ClassDef):
                for item in node.body:
                    if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                        found[f"{node.name}.{item.name}"] = item
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                for name in ast.walk(target):
                    if isinstance(name, ast.Name):
                        found[name.id] = node
        elif not isinstance(node, ast.Import | ast.ImportFrom):
            loose.append(node)
    return found, loose


def _walk_code(node: ast.AST) -> list[ast.AST]:
    """``ast.walk`` without type annotations: naming a class in a hint runs none of it."""
    found: list[ast.AST] = []
    pending = [node]
    while pending:
        current = pending.pop()
        found.append(current)
        for name, value in ast.iter_fields(current):
            if name in {"annotation", "returns"}:
                continue
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    pending.append(child)
    return found


def _walking(tree: ast.Module, module: str, helpers: dict[str, set[str]],
             scripts: set[str]) -> tuple[set[str], set[str], dict[str, ast.AST]]:
    """(definitions that walk themselves, definitions that call a walking helper, all)."""
    names, modules = _bindings(tree, module)
    definitions, _ = _definitions(tree)

    def helper_call(node: ast.AST) -> bool:
        """A call of a walking helper function, or a string naming a walking script."""
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                func = child.func
                if isinstance(func, ast.Name) and func.id in names:
                    source, attribute = names[func.id]
                    if attribute in helpers.get(source, ()):
                        return True
                elif (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)
                      and func.value.id in modules
                      and func.attr in helpers.get(modules[func.value.id], ())):
                    return True
            elif (isinstance(child, ast.Constant) and isinstance(child.value, str)
                  and any(re.search(rf"(?<![\w.-]){re.escape(script)}\b", child.value)
                          for script in scripts)):
                return True
        return False

    refs: dict[str, set[str]] = {}
    own: set[str] = set()
    borrowed: set[str] = set()
    readers: set[str] = set()
    documents: set[str] = set()
    for name, node in definitions.items():
        owner = name.split(".")[0] if "." in name else None
        used = set()
        for child in _walk_code(node):
            if isinstance(child, ast.Name):
                used.add(child.id)
            elif isinstance(child, ast.arg):
                used.add(child.arg)  # a fixture requested by name
            elif (owner and isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name)
                  and child.value.id in {"self", "cls", owner}):
                used.add(f"{owner}.{child.attr}")
        refs[name] = used
        if any(_is_walk(child) for child in ast.walk(node)):
            own.add(name)
        elif helper_call(node):
            borrowed.add(name)
        if any(_is_read(child) for child in ast.walk(node)):
            readers.add(name)
        if _names_document(node):
            documents.add(name)
    for found in (own, borrowed, readers, documents):
        changed = True
        while changed:
            changed = False
            for name, used in refs.items():
                if name in found or not used & found:
                    continue
                found.add(name)
                changed = True
    # A repository-rooted read of a fixed document list (`_text("README.md")`).
    own |= readers & documents
    return own, borrowed, definitions


def walking_helpers(root: Path = ROOT) -> tuple[dict[str, set[str]], set[str]]:
    """Helper module -> its walking top-level names, and the file names of walking scripts.

    A helper is a ``.py`` file under ``scripts/``, ``installer/`` or ``tests/`` that is
    not a test file; a name walks when it walks itself or calls another walking helper.
    """
    trees: dict[str, ast.Module] = {}
    for folder in HELPER_FOLDERS:
        for path in sorted((root / folder).rglob("*.py")):
            if "__pycache__" in path.parts or path.name.startswith("test_"):
                continue
            rel = path.relative_to(root).as_posix()
            trees[_module_of(rel)] = ast.parse(path.read_text(encoding="utf-8"))
    helpers: dict[str, set[str]] = {}
    changed = True
    while changed:
        changed = False
        for module, tree in trees.items():
            own, borrowed, _ = _walking(tree, module, helpers, set())
            names = {name.split(".")[0] for name in own | borrowed}
            if names - helpers.get(module, set()):
                helpers[module] = helpers.get(module, set()) | names
                changed = True
    scripts = {module.rsplit(".", 1)[-1] + ".py" for module in helpers
               if module.startswith(("scripts.", "installer."))}
    return helpers, scripts


def walking_tests(source: str, helpers: dict[str, set[str]] | None = None,
                  scripts: set[str] | None = None, module: str = "tests.probe") -> dict[str, bool]:
    """Each test that walks the tree -> whether it carries the ``guard`` marker.

    The key ``*`` stands for a walk at module level outside any definition.
    """
    tree = ast.parse(source)
    module_guard = _pytestmark_guard(tree.body)
    own, borrowed, definitions = _walking(tree, module, helpers or {}, scripts or set())
    _, loose = _definitions(tree)
    result: dict[str, bool] = {}
    for name, node in definitions.items():
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        owner, _, method = name.rpartition(".")
        if not method.startswith("test") or (owner and not owner.startswith("Test")):
            continue
        if name not in own | borrowed:
            continue
        marked = module_guard or _has_guard(node.decorator_list)
        if owner:
            cls = definitions[owner]
            assert isinstance(cls, ast.ClassDef)
            marked = marked or _has_guard(cls.decorator_list) or _pytestmark_guard(cls.body)
        result[name] = marked
    if any(_is_walk(child) for node in loose for child in ast.walk(node)):
        result["*"] = module_guard
    return result


def unmarked_walkers(root: Path = ROOT) -> dict[str, list[str]]:
    """Files under ``tests/`` with walking tests that lack the marker."""
    helpers, scripts = walking_helpers(root)
    found: dict[str, list[str]] = {}
    for path in sorted((root / "tests").rglob("test_*.py")):
        rel = path.relative_to(root).as_posix()
        if "__pycache__" in path.parts or rel in NOT_A_GUARD:
            continue
        walks = walking_tests(path.read_text(encoding="utf-8"), helpers, scripts, _module_of(rel))
        missing = [name for name, marked in walks.items()
                   if not marked and f"{rel}::{name}" not in NOT_A_GUARD]
        if missing:
            found[rel] = missing
    return found


def test_every_walking_test_carries_the_guard_marker() -> None:
    assert unmarked_walkers() == {}, (
        "these tests walk the repository: add `pytestmark = pytest.mark.guard` to the module, "
        "or @pytest.mark.guard to the test or its class, or a reason in NOT_A_GUARD")


def test_the_exemptions_are_exact() -> None:
    helpers, scripts = walking_helpers()
    stale = []
    for key in NOT_A_GUARD:
        rel, _, name = key.partition("::")
        path = ROOT / rel
        walks = walking_tests(path.read_text(encoding="utf-8"), helpers, scripts,
                              _module_of(rel)) if path.is_file() else {}
        if not walks or (name and name not in walks):
            stale.append(key)
    assert stale == [], f"NOT_A_GUARD names files that no longer walk: {stale}"


@pytest.mark.parametrize("walk", [
    'sorted(ROOT.rglob("*.py"))',
    'list(os.walk(ROOT))',
    'subprocess.run(["git", "ls-files", "-z"], cwd=ROOT)',
    'sorted(DOCS.glob("*.md"))',
    'sorted(Path(".").glob("docs/**/*.md"))',
])
def test_a_planted_walk_without_the_marker_is_reported(tmp_path: Path, walk: str) -> None:
    """The control: the scan finds an unmarked walker, through a helper and a fixture."""
    (tmp_path / "tests").mkdir()
    planted = tmp_path / "tests" / "test_planted.py"
    planted.write_text(
        "import os, subprocess\nfrom pathlib import Path\nimport pytest\n\n"
        f"def _files():\n    return {walk}\n\n"
        "@pytest.fixture\ndef tree():\n    return _files()\n\n"
        "def test_direct():\n    assert _files()\n\n"
        "def test_by_fixture(tree):\n    assert tree\n\n"
        "class TestRule:\n    def _scan(self):\n        return _files()\n\n"
        "    def test_method(self):\n        assert self._scan()\n\n"
        "def test_does_not_walk():\n    assert True\n",
        encoding="utf-8")
    assert unmarked_walkers(tmp_path) == {
        "tests/test_planted.py": ["test_direct", "test_by_fixture", "TestRule.test_method"]}


def test_a_walk_inside_an_imported_helper_is_reported(tmp_path: Path) -> None:
    """The control for helpers: a test that calls a walking script function, or runs
    the script, walks - also one that hands the helper ``tmp_path``: that needs its own
    ``NOT_A_GUARD`` entry with a reason, not a blanket exemption."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "check_tree.py").write_text(
        "from pathlib import Path\n\ndef _files(root):\n    return sorted(root.rglob('*.md'))\n\n"
        "def check_repo(root):\n    return [p for p in _files(root) if not p.read_text()]\n\n"
        "def unrelated():\n    return 1\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_uses.py").write_text(
        "import subprocess\nfrom scripts.check_tree import check_repo, unrelated\n"
        "from scripts import check_tree as ct\n\nREPO = None\n\n"
        "def test_real_tree():\n    assert check_repo(REPO) == []\n\n"
        "def test_through_the_module():\n    assert ct.check_repo(REPO) == []\n\n"
        "def test_by_subprocess():\n    subprocess.run(['python', 'scripts/check_tree.py'])\n\n"
        "def test_planted_tree(tmp_path):\n    assert check_repo(tmp_path) == []\n\n"
        "def test_unrelated():\n    assert unrelated() == 1\n", encoding="utf-8")
    assert unmarked_walkers(tmp_path) == {"tests/test_uses.py": [
        "test_real_tree", "test_through_the_module", "test_by_subprocess",
        "test_planted_tree"]}


def test_the_marker_on_the_module_the_class_or_the_test_satisfies_the_scan() -> None:
    source = (
        "import pytest\nfrom pathlib import Path\nR = Path('.')\n\n"
        "@pytest.mark.guard\ndef test_marked():\n    assert list(R.rglob('*'))\n\n"
        "@pytest.mark.guard\nclass TestRule:\n    def test_m(self):\n        assert list(R.rglob('*'))\n\n"
        "def test_unmarked():\n    assert list(R.rglob('*'))\n")
    assert walking_tests(source) == {"test_marked": True, "TestRule.test_m": True,
                                     "test_unmarked": False}
    marked_module = "import pytest\npytestmark = [pytest.mark.guard]\n" + source
    assert set(walking_tests(marked_module).values()) == {True}


def test_a_module_level_walk_feeds_the_tests_that_use_it() -> None:
    source = (
        "import pytest\nfrom pathlib import Path\n"
        "MODULES = sorted(Path('.').rglob('*.py'))\n\n"
        "@pytest.mark.parametrize('path', MODULES)\ndef test_each(path):\n    assert path\n\n"
        "def test_other():\n    assert True\n")
    assert walking_tests(source) == {"test_each": False}


def test_a_guard_mark_on_some_parameter_cases_does_not_count() -> None:
    source = (
        "import pytest\nfrom pathlib import Path\nR = Path('.')\n\n"
        "@pytest.mark.parametrize('x', [pytest.param(1, marks=pytest.mark.guard), 2])\n"
        "def test_cases(x):\n    assert list(R.rglob('*'))\n")
    assert walking_tests(source) == {"test_cases": False}
    assert walking_tests("import pytest\npytestmark = [pytest.param(1, marks=pytest.mark.guard)]\n"
                         + source.split("\n", 1)[1]) == {"test_cases": False}


def test_a_repository_rooted_read_of_a_document_list_is_a_walk() -> None:
    """``test_docs_truth.py``'s shape: ``(ROOT / name).read_text()`` over named documents."""
    source = (
        "from pathlib import Path\nROOT = Path(__file__).parents[2]\n"
        "DOCS = ('README.md', 'docs/roadmap.md')\n\n"
        "def _text(name):\n    return (ROOT / name).read_text()\n\n"
        "def test_docs():\n    assert all(_text(n) for n in DOCS)\n\n"
        "def test_fixture_plan():\n    assert _text('tests/fixtures/plan.ogp')\n\n"
        "def test_listing():\n    assert list(Path('docs').iterdir())\n\n"
        "def test_root_listing():\n    assert list((ROOT / 'docs').iterdir())\n\n"
        "def test_tmp(tmp_path):\n    assert not list(tmp_path.iterdir())\n")
    assert walking_tests(source) == {
        "test_docs": False, "test_listing": False, "test_root_listing": False}
