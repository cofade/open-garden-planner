"""Every test that walks the repository carries the ``guard`` marker (#1054, ADR-085).

A guard test reads the files of the repository (source, tests, documents,
workflows) and fails when a rule is broken; it does not run product code. Before
a push, the developer runs ``pytest tests/ -m "guard and not perf"`` beside the
tests that ``scripts/affected_tests.py`` selects, so a guard the marker misses
would run only on CI.

The scan parses each ``tests/**/test_*.py`` file. A test walks when its body, its
decorators or a fixture it requests - followed through the module's own
functions, methods and module-level names - calls ``rglob``, ``os.walk``, a
``glob`` or ``iterdir`` over a repository folder, runs ``git ls-files``, or reads
a named repository file through a repository-rooted path (a document, a workflow,
Python source such as the repository's ``tests/conftest.py``). It also walks when
it calls a helper that walks (a function of a ``scripts/``, ``installer/`` or
``tests/`` module, such as ``scripts.check_skill_citations.check_repo``) or names
a walking script's file (a subprocess). Each walking test needs a test-level
marker: on the module (``pytestmark``), on its class or on the test itself - a
mark inside ``pytest.param`` does not count. There is no automatic exemption, not
for ``tmp_path`` either: a walking test that is not a guard is listed in
``NOT_A_GUARD`` as ``file::test`` with its reason.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import NamedTuple

import pytest

from tests import source_index

pytestmark = pytest.mark.guard

ROOT = Path(__file__).resolve().parents[2]

#: Walking tests that are not guards: ``file::test`` -> reason. There is no automatic
#: exemption (not for ``tmp_path`` either): each test is listed with its reason.
#: Exact: a key whose test no longer walks fails ``test_the_exemptions_are_exact``.
NOT_A_GUARD: dict[str, str] = {
    # #1352 D3: the scope decision reads changed-file path lists, not repository
    # content; the paths in the parametrize cases are test fixtures, not walks.
    "tests/unit/test_ci_change_scope.py::test_scope": (
        "parametrised scope decision over synthetic changed-file lists; no repository read"),
    # Gate G5 (#814): builds a real app per domain; its source walk is G4's static map,
    # cross-checked against what each call really dispatched.
    "tests/parity/test_parity_scenarios.py::test_domain_scenarios": (
        "a product scenario run with a real app and server; the repository read only "
        "cross-checks G4's static tool map against the live dispatch"),
    "tests/parity/test_harness_self.py::test_the_harness_fails_on_every_planted_break": (
        "runs the scenario harness on a real app with planted operation breaks; the "
        "repository read is G4's static tool map, which run_scenario uses to decide whether "
        "to mark the document clean before a one-step call"),
    # Render-tier product tests (skipped without OGP_RENDER3D).
    "tests/integration/test_view3d_default_render.py::test_a_held_date_key_regrows_at_most_twice_a_second": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_default_render.py::test_a_hundred_edits_after_the_first_frame_are_all_in_3d": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_default_render.py::test_regrowing_the_same_plants_on_every_step_keeps_no_memory": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_default_render.py::test_the_app_starts_with_no_engine_module_loaded": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_default_render.py::test_the_first_3d_click_reaches_a_finished_frame_within_the_budget": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_default_render.py::test_without_the_interval_every_step_regrows": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_a_pan_step_beside_the_live_3d_view_costs_at_most_1_3_times": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_a_release_inside_the_pass_holds_on_a_real_device_too": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_a_start_that_died_leaves_its_marker": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_an_edit_is_in_a_finished_frame_within_50_ms_on_the_small_plan": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_dedicated_gpu_memory_does_not_grow_with_the_rebuilds": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_identical_reloads_re_admit_only_forged_plants_and_stay_flat": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_model_churn_alone_stays_under_the_plain_leak_bound": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_no_edit_moves_the_real_cameras_and_a_new_document_does_once": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_the_app_closes_clean_when_3d_was_never_opened": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_the_app_closes_clean_when_its_frames_are_paced_by_the_display": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_the_app_closes_clean_with_3d_hidden_again": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_the_app_closes_clean_with_3d_visible": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_the_apps_shortcuts_work_while_the_3d_window_has_the_focus": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_the_frozen_app_closes_clean_too": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_the_large_plan_is_measured_and_not_judged": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_the_next_start_is_in_compatibility_mode_and_says_so": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_the_positive_control_fails_on_exactly_that_gate": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_the_same_rebuilds_stay_under_the_bound_in_a_view_that_presents_nothing": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_the_workspace_released_the_engines_caches_after_every_rebuild": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_try_hardware_takes_effect_with_the_next_start": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_twenty_rebuilds_of_the_engine_scene_stay_under_the_leak_bound": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_webengine_renders_before_and_after_the_3d_host_exists": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_what_a_readback_per_rebuild_costs_a_view_that_presents_nothing_is_reported": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_what_the_soak_reads_without_the_release_is_reported": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    "tests/integration/test_view3d_workspace_render.py::test_without_532_dedicated_gpu_memory_would_stay_under_the_plain_leak_bound": (
        "render-tier product test; the workspace-gate helper reads its own log"),
    # Single tests: each walks only a tree it planted.
    # These hand a walking helper (a script's `check`, `main`, `run`) a tmp_path tree.
    "tests/integration/test_ci_quality_workflows.py::test_pr_check_cli_rejects_missing_results_and_changed_head": "hands the helper a tmp_path tree",
    "tests/integration/test_view3d_workspace.py::test_a_replaced_document_reaches_the_workspace_through_the_scenes_signal_alone": "hands the helper a tmp_path tree",
    "tests/integration/test_workspace_gate.py::test_the_guard_refuses_a_store_under_any_other_organisation": "hands the helper a tmp_path tree",
    "tests/unit/test_plant_art_mutation_script.py::test_run_reports_what_pytest_did": "hands the helper a tmp_path tree",
    "tests/unit/test_scene3d_builders_mutation_script.py::test_only_exit_code_1_with_a_failed_test_is_a_kill": "hands the helper a tmp_path tree",
    "tests/unit/test_scene3d_builders_mutation_script.py::test_a_run_that_is_not_all_kills_fails_the_script": "hands the helper a tmp_path tree",
    "tests/unit/test_scene3d_builders_mutation_script.py::test_it_refuses_a_dirty_tree": "hands the helper a tmp_path tree",
    "tests/unit/test_scene3d_builders_mutation_script.py::test_a_restore_that_fails_for_a_moment_is_tried_again": "hands the helper a tmp_path tree",
    "tests/unit/test_scene3d_mutation_script.py::test_only_failed_tests_count_as_a_kill": "hands the helper a tmp_path tree",
    "tests/unit/test_scene3d_mutation_script.py::test_a_broken_run_fails_the_script": "hands the helper a tmp_path tree",
    "tests/unit/test_quick3d_boundary.py::test_importing_the_package_is_free": "hands the helper a tmp_path tree",
    "tests/integration/test_distribution_inventory_pipeline.py::test_pipeline_generates_and_verifies_a_bundle": "hands the helper a tmp_path tree",
    # #823: a refused export must write nothing, checked by globbing the test's own tmp_path.
    "tests/unit/test_file_actions_operations.py::test_export_svg_refuses_a_width_out_of_range_and_a_missing_folder": "globs only its own tmp_path for a file a refusal must not write",
    "tests/integration/test_agent_file_actions.py::test_export_png_over_mcp_refuses_out_of_range_and_writes_nothing": "globs only its own tmp_path for a file a refusal must not write",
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
    "tests/unit/test_run_render_tier.py::test_every_phase_shares_one_qt_cache_folder_and_a_named_one_is_kept": "hands the helper a tmp_path tree",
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

#: The shared source index (#1055): each of its public functions lists, reads or
#: parses repository files, so a call of any of them is a walk - also ``text`` and
#: ``tree``, whose own bodies hold no ``rglob`` or rooted read the scan could see.
#: The rule over-approximates on purpose: a control that hands a dispatching helper
#: (``tree_or_parse``) only a ``tmp_path`` probe is marked too, so a guard's controls
#: run beside it in the guard set.
SOURCE_INDEX = "tests.source_index"


#: File names and folders a document read names: a repository-rooted read of one
#: of these is a guard (``test_docs_truth.py`` reads a fixed list of documents; a test
#: that parses the repository's own ``tests/conftest.py`` reads Python source).
DOCUMENT = re.compile(
    r"(\.(md|ya?ml|toml|py)$)|(^|/)(docs|\.github|\.claude|\.agents|\.codex)(/|$)")


#: Parameter names in helper modules (``scripts/``, ``installer/``, ``tests/``)
#: that carry a repository root (#1096).
_ROOT_PARAM_NAMES = frozenset({"root", "repo", "repo_root", "project_root"})


def _is_file_path_expr(node: ast.AST) -> bool:
    """True when *node* builds a path from ``__file__`` (e.g. ``Path(__file__).resolve().parents[2]``)."""
    return any(isinstance(c, ast.Name) and c.id == "__file__" for c in ast.walk(node))


def _repository_receiver(node: ast.AST, local_roots: set[str] | None = None) -> bool:
    """A module constant (``ROOT``, ``DOCS``), ``Path("literal")``, or a local root (#1096)."""
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            if child.id.isupper() and len(child.id) > 1:
                return True
            if local_roots and child.id in local_roots:
                return True
        if (isinstance(child, ast.Call) and getattr(child.func, "id", "") == "Path"
                and child.args and isinstance(child.args[0], ast.Constant)):
            return True
    return False


def _is_path_root_expr(node: ast.AST, local_roots: set[str]) -> bool:
    """True when *node* is a repository-rooted path expression (not e.g. ``SimClock(NOON)``)."""
    if _is_file_path_expr(node):
        return True
    if isinstance(node, ast.Name):
        return (node.id.isupper() and len(node.id) > 1) or node.id in local_roots
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _is_path_root_expr(node.left, local_roots)
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name) and func.id == "Path" and node.args:
            return isinstance(node.args[0], ast.Constant) or _is_path_root_expr(node.args[0], local_roots)
        if isinstance(func, ast.Attribute) and func.attr in {"resolve", "parent"}:
            return _is_path_root_expr(func.value, local_roots)
    if isinstance(node, ast.Attribute) and node.attr in {"parent", "parents"}:
        return _is_path_root_expr(node.value, local_roots)
    if isinstance(node, ast.Subscript):
        return _is_path_root_expr(node.value, local_roots)
    return False


def _target_names(target: ast.AST) -> list[str]:
    """Plain local variable names bound by *target* (never attributes like ``self.x``)."""
    if isinstance(target, ast.Name):
        return [target.id] if not target.id.isupper() else []
    if isinstance(target, ast.Tuple | ast.List):
        out: list[str] = []
        for elt in target.elts:
            out.extend(_target_names(elt))
        return out
    return []


def _local_roots(
    node: ast.AST,
    nodes: list[ast.AST],
    *,
    helper_module: bool = False,
) -> set[str]:
    """Lower-case local names inside *node* that hold repository-rooted paths (#1096)."""
    roots: set[str] = set()
    if helper_module and isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        for arg in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs):
            if arg.arg in _ROOT_PARAM_NAMES:
                roots.add(arg.arg)
    # Reuse the single ast.walk(node) from _facts and filter once to binding statements.
    bindings = [
        child for child in nodes if isinstance(child, ast.Assign | ast.AnnAssign | ast.For)
    ]
    if not bindings:
        return roots
    # Two passes capture `root = Path(__file__)...; docs = root / 'docs'`.
    for _ in range(2):
        changed = False
        for child in bindings:
            if isinstance(child, ast.Assign) and child.value is not None:
                if _is_path_root_expr(child.value, roots):
                    for target in child.targets:
                        before = len(roots)
                        roots.update(_target_names(target))
                        changed = changed or len(roots) != before
            elif isinstance(child, ast.AnnAssign) and child.value is not None:
                if _is_path_root_expr(child.value, roots):
                    before = len(roots)
                    roots.update(_target_names(child.target))
                    changed = changed or len(roots) != before
            elif isinstance(child, ast.For) and _is_path_root_expr(child.iter, roots):
                before = len(roots)
                roots.update(_target_names(child.target))
                changed = changed or len(roots) != before
        if not changed:
            break
    return roots


def _call_passes_repo_root(call: ast.Call, local_roots: set[str] | None) -> bool:
    """True when any argument to *call* is a repository-rooted path (#1096)."""
    roots = local_roots or set()
    args = [*call.args, *(kw.value for kw in call.keywords)]
    return any(_is_path_root_expr(arg, roots) for arg in args)


def _is_walk(node: ast.AST, local_roots: set[str] | None = None) -> bool:
    """``rglob``, ``os.walk``, ``git ls-files``, or a ``glob``/``iterdir`` over a
    repository folder.

    A ``glob`` counts when its pattern recurses (``**``) or its receiver is
    repository-rooted (a module constant such as ``ROOT``, ``DOCS``, ``WORKFLOWS``,
    ``Path("docs")``, or a local root / helper root parameter); ``iterdir`` counts
    with such a receiver. A ``tmp_path`` glob does not.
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
            return recursive or _repository_receiver(func.value, local_roots)
        if isinstance(func, ast.Attribute) and func.attr == "iterdir":
            return _repository_receiver(func.value, local_roots)
    return isinstance(node, ast.Constant) and node.value == "ls-files"


def _is_read(node: ast.AST, local_roots: set[str] | None = None) -> bool:
    """A repository-rooted file read or metadata check (``read_text``, ``stat``, ``exists``, ``is_file``)."""
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr in {
        "read_text", "read_bytes", "open", "stat", "exists", "is_file",
    }:
        return _repository_receiver(func.value, local_roots)
    if isinstance(func, ast.Name) and func.id == "open" and node.args:
        return _repository_receiver(node.args[0], local_roots)
    return False


def _names_document(nodes: list[ast.AST]) -> bool:
    """A string constant among ``nodes`` (a definition's walk) names a document."""
    return any(isinstance(c, ast.Constant) and isinstance(c.value, str)
               and DOCUMENT.search(c.value) for c in nodes)


def _is_guard_mark(node: ast.expr) -> bool:
    """``pytest.mark.guard`` itself (or called): not a mark inside ``pytest.param``."""
    if isinstance(node, ast.Call):
        node = node.func
    return (isinstance(node, ast.Attribute) and node.attr == "guard"
            and isinstance(node.value, ast.Attribute) and node.value.attr == "mark")


def _has_guard(decorators: list[ast.expr]) -> bool:
    return any(_is_guard_mark(decorator) for decorator in decorators)


def _pytestmark_guard(body: list[ast.stmt]) -> bool:
    """``pytestmark = pytest.mark.guard`` — delegates to ``scripts.affected_tests.body_marked`` (#1080)."""
    from scripts.affected_tests import body_marked

    return body_marked(body, "guard")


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
                else:
                    modules[alias.name] = alias.name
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


class _Facts(NamedTuple):
    """What a module's definitions do that does not depend on the helper table.

    The helper fixed point asks ``_walking`` about every module again on each pass;
    these parts it computes once per module (#1055).
    """

    names: dict[str, tuple[str, str]]
    modules: dict[str, str]
    definitions: dict[str, ast.AST]
    refs: dict[str, set[str]]
    nodes: dict[str, list[ast.AST]]
    walks: set[str]
    readers: set[str]
    documents: set[str]


    roots: dict[str, set[str]]


def _facts(tree: ast.Module, module: str, *, helper_module: bool = False) -> _Facts:
    names, modules = _bindings(tree, module)
    definitions, _ = _definitions(tree)
    refs: dict[str, set[str]] = {}
    nodes_of: dict[str, list[ast.AST]] = {}
    roots_of: dict[str, set[str]] = {}
    walks: set[str] = set()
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
        nodes = nodes_of[name] = list(ast.walk(node))  # one walk serves every question
        roots = roots_of[name] = _local_roots(node, nodes, helper_module=helper_module)
        if any(_is_walk(child, roots) for child in nodes):
            walks.add(name)
        if any(_is_read(child, roots) for child in nodes):
            readers.add(name)
        if _names_document(nodes):
            documents.add(name)
    return _Facts(names, modules, definitions, refs, nodes_of, walks, readers, documents, roots_of)


def _walking(tree: ast.Module, module: str, helpers: dict[str, set[str]],
             scripts: set[str], facts: _Facts | None = None,
             root_helpers: dict[str, set[str]] | None = None,
             ) -> tuple[set[str], set[str], dict[str, ast.AST]]:
    """(definitions that walk themselves, definitions that call a walking helper, all).

    ``facts`` is ``_facts(tree, module)`` when the caller already has it.
    """
    if facts is None:
        facts = _facts(tree, module)
    names, modules, definitions, refs = facts.names, facts.modules, facts.definitions, facts.refs
    r_helpers = root_helpers or {}

    # One alternation for all script names: the same verdict as one search per name.
    script_name = re.compile("|".join(
        rf"(?<![\w.-]){re.escape(script)}\b" for script in sorted(scripts))) if scripts else None

    def _matches(call: ast.Call, table: dict[str, set[str]], *, deep_only_with_root: bool = False,
                 local_roots: set[str] | None = None) -> bool:
        func = call.func
        if isinstance(func, ast.Name) and func.id in names:
            source, attribute = names[func.id]
            return attribute in table.get(source, ())
        if isinstance(func, ast.Attribute):
            # 0) Dynamic `importlib.import_module("scripts.x").f(...)` (#1080).
            if isinstance(func.value, ast.Call):
                inner = func.value.func
                inner_name = inner.attr if isinstance(inner, ast.Attribute) else getattr(inner, "id", "")
                if (
                    inner_name == "import_module"
                    and func.value.args
                    and isinstance(func.value.args[0], ast.Constant)
                    and isinstance(func.value.args[0].value, str)
                ):
                    target_mod = func.value.args[0].value
                    if func.attr in table.get(target_mod, ()):
                        return True
            # Unwind attribute chains: `sc.Repository.scan(ROOT)`,
            # `scripts.scanner.Repository.scan(ROOT)`, `Repository.scan(ROOT)` (#1090).
            parts: list[str] = []
            cur: ast.AST = func
            while isinstance(cur, ast.Attribute):
                parts.append(cur.attr)
                cur = cur.value
            if not isinstance(cur, ast.Name):
                return False
            parts.append(cur.id)
            parts.reverse()
            # 1) Match longest imported module prefix (aliased or dotted `import a.b`).
            for split in range(len(parts) - 1, 0, -1):
                prefix = ".".join(parts[:split])
                if prefix in modules:
                    rest = parts[split:]
                    target = ".".join(rest)
                    mod_helpers = table.get(modules[prefix], ())
                    if target in mod_helpers:
                        has_args = bool(call.args or call.keywords)
                        return not (len(rest) >= 2 and deep_only_with_root and has_args and not _call_passes_repo_root(call, local_roots))
                    break
            # 2) Match `from mod import Class; Class.method(...)`.
            if parts[0] in names:
                source, attribute = names[parts[0]]
                rest = parts[1:]
                target = f"{attribute}.{'.'.join(rest)}" if rest else attribute
                if target in table.get(source, ()):
                    has_args = bool(call.args or call.keywords)
                    return not (rest and deep_only_with_root and has_args and not _call_passes_repo_root(call, local_roots))
        return False

    def helper_call(nodes: list[ast.AST], local_roots: set[str]) -> bool:
        """A call of a walking helper function, or a string naming a walking script."""
        for child in nodes:
            if isinstance(child, ast.Call):
                if _matches(child, helpers, deep_only_with_root=True, local_roots=local_roots):
                    return True
                if r_helpers and _matches(child, r_helpers) and _call_passes_repo_root(child, local_roots):
                    return True
            elif (script_name is not None and isinstance(child, ast.Constant)
                  and isinstance(child.value, str) and script_name.search(child.value)):
                return True
        return False

    own = set(facts.walks)
    borrowed = {name for name in definitions
                if name not in own and helper_call(facts.nodes[name], facts.roots[name])}
    readers = set(facts.readers)
    documents = set(facts.documents)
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


def _python_files(root: Path, folder: str, pattern: str = "*.py") -> list[Path]:
    """The files of ``root / folder``: the shared source index for this repository
    (#1055), a walk of its own for a planted tree (``tmp_path``)."""
    if root == ROOT:
        return list(source_index.files(folder, pattern))
    return sorted(path for path in (root / folder).rglob(pattern)
                  if "__pycache__" not in path.parts)


def _tree_of(root: Path, path: Path) -> ast.Module:
    """The module's tree; shared through the index for this repository, so only read it."""
    if root == ROOT:
        return source_index.tree(path)
    return ast.parse(path.read_text(encoding="utf-8"))


#: ``walking_helpers(ROOT)``, computed once per process: the fixed point over every
#: helper module is the scan's largest cost, and three tests ask for it.
_REPOSITORY_HELPERS: tuple[dict[str, set[str]], set[str], dict[str, set[str]]] | None = None


def walking_helpers(root: Path = ROOT) -> tuple[dict[str, set[str]], set[str]]:
    """Helper module -> its walking top-level names, and the file names of walking scripts.

    A helper is a ``.py`` file under ``scripts/``, ``installer/`` or ``tests/`` that is
    not a test file; a name walks when it walks itself or calls another walking helper.
    Each call returns its own copy.
    """
    helpers, scripts, _ = _cached_helpers(root)
    return helpers, scripts


def _cached_helpers(root: Path = ROOT) -> tuple[dict[str, set[str]], set[str], dict[str, set[str]]]:
    global _REPOSITORY_HELPERS
    if root == ROOT:
        if _REPOSITORY_HELPERS is None:
            _REPOSITORY_HELPERS = _walking_helpers(root)
        helpers, scripts, root_helpers = _REPOSITORY_HELPERS
        return (
            {module: set(names) for module, names in helpers.items()},
            set(scripts),
            {module: set(names) for module, names in root_helpers.items()},
        )
    return _walking_helpers(root)


def _walking_helpers(root: Path) -> tuple[dict[str, set[str]], set[str], dict[str, set[str]]]:
    trees: dict[str, ast.Module] = {}
    for folder in HELPER_FOLDERS:
        for path in _python_files(root, folder):
            if path.name.startswith("test_"):
                continue
            rel = path.relative_to(root).as_posix()
            trees[_module_of(rel)] = _tree_of(root, path)
    facts = {module: _facts(tree, module) for module, tree in trees.items()}
    helpers: dict[str, set[str]] = {}
    if SOURCE_INDEX in trees:
        helpers[SOURCE_INDEX] = {
            node.name for node in trees[SOURCE_INDEX].body
            if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")}
    changed = True
    while changed:
        changed = False
        for module, tree in trees.items():
            own, borrowed, _ = _walking(tree, module, helpers, set(), facts[module])
            names = set(own | borrowed)
            if names - helpers.get(module, set()):
                helpers[module] = helpers.get(module, set()) | names
                changed = True
    # Second table (#1096): scripts/ helpers that walk/read under a `root`/`repo`
    # parameter (such as `generate_doc_indexes.check(REPO)` or `Repository.scan(ROOT)`).
    # A test calling one of these is only a walker when it passes a repository-rooted
    # argument, so `tmp_path` unit tests are never falsely flagged.
    root_facts = {
        module: _facts(tree, module, helper_module=True)
        for module, tree in trees.items()
        if module.startswith("scripts.")
    }
    root_helpers: dict[str, set[str]] = {}
    changed = True
    while changed:
        changed = False
        combined = {
            mod: helpers.get(mod, set()) | root_helpers.get(mod, set())
            for mod in helpers.keys() | root_helpers.keys()
        }
        for module, f in root_facts.items():
            own, borrowed, _ = _walking(
                trees[module], module, combined, set(), f,
            )
            names = set(own | borrowed) - helpers.get(module, set())
            if names - root_helpers.get(module, set()):
                root_helpers[module] = root_helpers.get(module, set()) | names
                changed = True
    scripts = {module.rsplit(".", 1)[-1] + ".py" for module in helpers
               if module.startswith(("scripts.", "installer."))}
    return helpers, scripts, root_helpers


def walking_tests(source: str | ast.Module, helpers: dict[str, set[str]] | None = None,
                  scripts: set[str] | None = None, module: str = "tests.probe",
                  root_helpers: dict[str, set[str]] | None = None) -> dict[str, bool]:
    """Each test that walks the tree -> whether it carries the ``guard`` marker.

    ``source`` is the module's text, or its parsed tree (only read here). The key
    ``*`` stands for a walk at module level outside any definition.
    """
    tree = ast.parse(source) if isinstance(source, str) else source
    module_guard = _pytestmark_guard(tree.body)
    own, borrowed, definitions = _walking(
        tree, module, helpers or {}, scripts or set(), root_helpers=root_helpers,
    )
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
    helpers, scripts, root_helpers = _cached_helpers(root)
    found: dict[str, list[str]] = {}
    for path in _python_files(root, "tests", "test_*.py"):
        rel = path.relative_to(root).as_posix()
        walks = walking_tests(
            _tree_of(root, path), helpers, scripts, _module_of(rel), root_helpers=root_helpers,
        )
        missing = [name for name, marked in walks.items()
                   if not marked and f"{rel}::{name}" not in NOT_A_GUARD]
        if missing:
            found[rel] = missing
    return found


@pytest.mark.slow_ok(ceiling=40, reason=(
    "a semantic AST pass (_facts) over each test file; the helper fixed point is "
    "warmed outside the timed phases. The pass grows with the number of tests and "
    "reached 20.4 s on CI (#1165). A text pre-filter keeps nearly every file, since a "
    "walk is found by what a call does, not by a name"))
def test_every_walking_test_carries_the_guard_marker() -> None:
    assert unmarked_walkers() == {}, (
        "these tests walk the repository: add `pytestmark = pytest.mark.guard` to the module, "
        "or @pytest.mark.guard to the test or its class, or a reason in NOT_A_GUARD")


def test_the_exemptions_are_exact() -> None:
    helpers, scripts, root_helpers = _cached_helpers()
    stale = []
    for key in NOT_A_GUARD:
        rel, _, name = key.partition("::")
        path = ROOT / rel
        walks = walking_tests(source_index.tree(path), helpers, scripts,
                              _module_of(rel), root_helpers=root_helpers) if path.is_file() else {}
        if not name or name not in walks:  # a whole-file key is not accepted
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


def test_a_call_of_the_source_index_is_a_walk(tmp_path: Path) -> None:
    """The control for #1055: ``text`` and ``tree`` read through a parameter, so the
    scan sees no walk in their bodies; the index's rule makes every public call count."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "source_index.py").write_text(
        "import functools\n\n@functools.cache\ndef text(path):\n"
        "    return path.read_text()\n\n@functools.cache\ndef tree(path):\n"
        "    return text(path)\n\ndef _private(path):\n    return path\n", encoding="utf-8")
    (tmp_path / "tests" / "test_reads.py").write_text(
        "from tests import source_index\nfrom tests.source_index import tree\n\n"
        "def test_text():\n    assert source_index.text(None)\n\n"
        "def test_tree():\n    assert tree(None)\n\n"
        "def test_private():\n    assert source_index._private(None)\n", encoding="utf-8")
    assert unmarked_walkers(tmp_path) == {"tests/test_reads.py": ["test_text", "test_tree"]}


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


def test_a_repository_rooted_read_of_python_source_is_a_walk() -> None:
    """``test_app_data_isolation.py``'s shape: parse the repository's own conftest."""
    source = (
        "import ast\nfrom pathlib import Path\nROOT = Path(__file__).parents[2]\n\n"
        "def test_conftest_redirects():\n"
        "    tree = ast.parse((ROOT / 'tests' / 'conftest.py').read_text())\n    assert tree\n")
    assert walking_tests(source) == {"test_conftest_redirects": False}


def test_a_whole_file_exemption_is_not_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    rel = "tests/unit/test_guard_marker.py"
    monkeypatch.setitem(NOT_A_GUARD, rel, "a whole file")
    with pytest.raises(AssertionError, match="no longer walk"):
        test_the_exemptions_are_exact()


def test_attribute_chain_helper_with_repo_root_is_reported(tmp_path: Path) -> None:
    """Planted control for #1090: ``module.Class.method(ROOT)``, ``import scripts.scanner``,
    and ``from scripts.scanner import Repository`` all catch ``Repository.scan(ROOT)``, while
    ``tmp_path`` and a non-walking sibling method ``Repository.noop(ROOT)`` are not flagged."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "scanner.py").write_text(
        "from pathlib import Path\n\n"
        "class Repository:\n"
        "    @classmethod\n"
        "    def scan(cls, root: Path) -> list[Path]:\n"
        "        return sorted(root.rglob('*.py'))\n\n"
        "    @classmethod\n"
        "    def noop(cls, root: Path) -> int:\n"
        "        return 0\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_attr.py").write_text(
        "from pathlib import Path\n"
        "import scripts.scanner\n"
        "import scripts.scanner as sc\n"
        "from scripts.scanner import Repository\n\n"
        "ROOT = Path(__file__).resolve().parents[1]\n\n"
        "def test_aliased():\n"
        "    assert sc.Repository.scan(ROOT)\n\n"
        "def test_unaliased():\n"
        "    assert scripts.scanner.Repository.scan(ROOT)\n\n"
        "def test_from_import():\n"
        "    assert Repository.scan(ROOT)\n\n"
        "def test_noop():\n"
        "    assert sc.Repository.noop(ROOT) == 0\n\n"
        "def test_tmp(tmp_path):\n"
        "    assert sc.Repository.scan(tmp_path) == []\n",
        encoding="utf-8",
    )
    assert unmarked_walkers(tmp_path) == {
        "tests/test_attr.py": ["test_aliased", "test_unaliased", "test_from_import"]
    }


def test_module_with_both_ordinary_and_root_only_helpers_keeps_both(tmp_path: Path) -> None:
    """#1096 review: root-helper pass must union per-module helper sets, never overwrite."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "mixed.py").write_text(
        "from pathlib import Path\n\n"
        "class Scanner:\n"
        "    @classmethod\n"
        "    def recursive(cls, root: Path) -> list[Path]:\n"
        "        return sorted(root.rglob('*.py'))\n\n"
        "    @classmethod\n"
        "    def flat(cls, root: Path) -> list[Path]:\n"
        "        return sorted((root / 'docs').glob('*.md'))\n",
        encoding="utf-8",
    )
    (tmp_path / "scripts" / "caller.py").write_text(
        "from pathlib import Path\n"
        "from scripts.mixed import Scanner\n\n"
        "def wrapper(root: Path) -> list[Path]:\n"
        "    return Scanner.recursive(root)\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_mixed.py").write_text(
        "from pathlib import Path\n"
        "from scripts.caller import wrapper\n\n"
        "ROOT = Path(__file__).resolve().parents[1]\n\n"
        "def test_calls_wrapper():\n"
        "    assert wrapper(ROOT) == []\n",
        encoding="utf-8",
    )
    helpers, _scripts, root_helpers = _walking_helpers(tmp_path)
    assert "Scanner.recursive" in helpers.get("scripts.mixed", set())
    assert "Scanner.flat" in root_helpers.get("scripts.mixed", set())
    assert unmarked_walkers(tmp_path) == {"tests/test_mixed.py": ["test_calls_wrapper"]}


def test_root_param_helper_stat_exists_loop_var_and_local_root_are_reported(tmp_path: Path) -> None:
    """Planted controls for #1096: root-parameter helper, .stat()/.exists()/.is_file(),
    loop variable over a module constant, and lower-case local root from __file__."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "doc_check.py").write_text(
        "from pathlib import Path\n\n"
        "def check(root: Path) -> list[Path]:\n"
        "    return sorted((root / 'docs').glob('*.md'))\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_shapes.py").write_text(
        "from pathlib import Path\n"
        "from scripts import doc_check as dc\n\n"
        "REPO = Path(__file__).resolve().parents[1]\n"
        "_DOCS = (REPO / 'docs' / 'a.md',)\n\n"
        "def test_root_helper():\n"
        "    assert dc.check(REPO) == []\n\n"
        "def test_root_helper_tmp(tmp_path):\n"
        "    assert dc.check(tmp_path) == []\n\n"
        "def test_stat_size():\n"
        "    assert (REPO / 'README.md').stat().st_size > 0\n\n"
        "def test_exists_doc():\n"
        "    assert (REPO / 'docs' / 'roadmap.md').exists()\n\n"
        "def test_loop_var():\n"
        "    for p in _DOCS:\n"
        "        assert p.read_text()\n\n"
        "def test_local_root():\n"
        "    root = Path(__file__).resolve().parents[1]\n"
        "    assert (root / 'docs' / 'readme.md').read_text()\n",
        encoding="utf-8",
    )
    assert unmarked_walkers(tmp_path) == {
        "tests/test_shapes.py": [
            "test_root_helper",
            "test_stat_size",
            "test_exists_doc",
            "test_loop_var",
            "test_local_root",
        ]
    }


def test_helper_detection_covers_dotted_import_classmethod_and_import_module(tmp_path: Path) -> None:
    """#1080: unaliased `import scripts.x`, imported classmethod, and `importlib.import_module`."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "scripts" / "walker.py").write_text(
        "from pathlib import Path\n\n"
        "def walk_all():\n"
        "    return list(Path('src').rglob('*.py'))\n\n"
        "class Scanner:\n"
        "    @classmethod\n"
        "    def scan(cls):\n"
        "        return list(Path('src').rglob('*.py'))\n",
        encoding="utf-8",
    )
    (tmp_path / "tests" / "test_calls.py").write_text(
        "import importlib\n"
        "import scripts.walker\n"
        "from scripts.walker import Scanner\n\n"
        "def test_dotted():\n"
        "    assert scripts.walker.walk_all() is not None\n\n"
        "def test_classmethod():\n"
        "    assert Scanner.scan() is not None\n\n"
        "def test_dynamic():\n"
        "    assert importlib.import_module('scripts.walker').walk_all() is not None\n",
        encoding="utf-8",
    )
    assert unmarked_walkers(tmp_path) == {
        "tests/test_calls.py": ["test_dotted", "test_classmethod", "test_dynamic"]
    }


WARM_REASON = (
    "computes the helper fixed point and parses tests/test_*.py once for the guard-marker "
    "tests so lazy AST parsing in source_index.warm() (#1106) never pushes a test over budget"
)


def warm_shared_caches() -> None:
    """Fill this module's per-process cache (the fixed point over every helper module
    plus the test-file ASTs this module walks) before the first test of a budgeted run
    (#1059, #1106)."""
    walking_helpers()
    for path in _python_files(ROOT, "tests", "test_*.py"):
        source_index.tree(path)
