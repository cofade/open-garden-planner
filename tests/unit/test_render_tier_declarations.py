"""#1052: every render-tier test is declared an ALONE or a PARALLEL test, and its mark agrees.

``scripts/run_render_tier.py`` runs the render tier in phases: the PARALLEL tests on
several workers (``--dist loadfile``: one module per worker, so a module's driver starts
once), then the ALONE tests one at a time. A test belongs in ALONE when it asserts a time,
a frame rate, a memory value or a growth rate; has the ``perf`` or ``soak`` marker; needs
the keyboard focus, a front window, full screen, a maximised or minimised window or the
screen geometry; renders above 1920 x 1080, a Beauty Board or the Ultra preset; or fails
when a bounded wait runs out (a hang guard far above the measured time is not such a wait).
Everything else is PARALLEL. ``render_alone`` in ``quick3d_render_support`` is the mark.

The two lists are exact. A new test in a render-tier file fails ``test_every_render_tier_
test_is_declared`` until a person puts it in one of them, which is the moment to decide.
The keyword scan (test 4) is a net, not a proof: a time the DRIVER measured reaches the
test as a number in a dictionary, which ``test_perf_marker_guard.py`` cannot see (#1049).
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SUPPORT = "tests.integration.quick3d_render_support"
#: A render-tier file imports one of these from the support module.
TIER_NAMES = frozenset({"render_tier", "render_tier_skip_reason"})
#: A name or string key in a PARALLEL test's comparison that reads like a time, a rate or
#: a memory figure. The issue's pattern, with ``_ms`` / ``_s`` / ``ms`` anchored at the
#: end of the token: unanchored, ``_s`` matched every ``_size`` and ``_share``.
TIMING = re.compile(r"(?:_ms|_s|ms)$|p95|median|fps|mb_per_cycle|slope|stall|wait")

ALONE: dict[str, set[str]] = {
    "tests/integration/test_agent_render_while_planned_render.py": {
        "test_an_agent_gets_pictures_while_the_owner_sees_only_the_plan",
    },
    "tests/integration/test_built_materials_render.py": set(),
    "tests/integration/test_capture_device_loss_render.py": set(),
    "tests/integration/test_directors_cut_render.py": {
        "test_a_4k_picture_keeps_the_low_suns_horizon_band_within_1080ps_look",
        "test_a_capture_at_the_views_size_is_the_view",
        "test_a_capture_from_a_camera_is_what_the_view_shows_from_there",
        "test_a_saved_photo_has_the_blur_its_preview_shows",
        "test_a_still_pictures_fitted_shadows_change_only_its_own_frame",
        "test_another_camera_moves_nothing_on_screen",
        "test_blur_on_the_ultra_preset_draws_and_does_not_take_the_render_thread_down",
        "test_every_size_comes_out_exact_and_shows_something",
        "test_no_blur_with_a_focus_is_the_view_to_the_level",
        "test_photo_settings_develop_the_picture_and_off_is_the_view_again",
        "test_the_agents_picture_refuses_cleanly_and_changes_nothing",
        "test_the_blur_bleeds_no_sharp_colour_and_softens_a_near_edge",
        "test_the_blur_slider_moves_the_picture_and_keeps_the_focus_sharp",
        "test_the_engine_reported_nothing",
        "test_the_window_is_behind_and_renders_all_the_same",
    },
    "tests/integration/test_drape_legend_render.py": set(),
    "tests/integration/test_living_garden_render.py": {
        "test_the_living_board_renders_every_shot",
        "test_the_particles_cost_at_most_fifteen_percent_of_a_frame_at_medium",
        "test_under_cloud_open_snow_has_no_rim_and_stays_with_low",
        "test_with_reduced_motion_the_idle_frame_counter_stays_at_zero",
    },
    "tests/integration/test_meadow_render.py": {
        "test_the_default_framing_is_no_felt_table",
    },
    "tests/integration/test_plant_forge_flower_budget.py": {
        "test_a_garden_in_flower_costs_the_engine_little_more_than_out_of_flower",
    },
    "tests/integration/test_plant_forge_workspace.py": {
        "test_a_forged_tree_regrown_in_place_draws_what_a_fresh_build_draws",
        "test_real_engine_scrubs_300_models_within_frame_budget",
        "test_real_engine_scrubs_the_same_forged_models",
    },
    "tests/integration/test_quick3d_engine.py": {
        "test_an_edit_is_on_screen_within_the_frame_budget",
        "test_the_2d_pan_step_costs_the_same_with_the_3d_container_visible",
        "test_the_plan_opens_in_a_reportable_time",
    },
    "tests/integration/test_quick3d_lifecycle.py": {
        "test_a_call_order_is_answered_truthfully",
        "test_a_child_of_the_matrix_cannot_see_the_developers_data",
        "test_a_failing_qml_binding_reaches_health",
        "test_a_graphics_device_that_cannot_be_created_is_reported_not_fatal",
        "test_a_healthy_host_says_so_and_counts_its_frames_on_the_gui_thread",
        "test_a_minimised_window_refuses_and_does_not_keep_the_caller_waiting",
        "test_a_pane_beyond_the_screens_edge_gets_a_frame_or_a_prompt_refusal_and_answers_when_it_is_back",
        "test_a_python_message_handler_beside_a_shown_window_deadlocks",
        "test_a_seeded_random_order_never_yields_a_wrong_frame",
        "test_a_view_that_nothing_draws_is_refused_promptly_and_answers_when_painting_resumes",
        "test_a_window_the_user_closed_is_hidden_not_new",
        "test_after_wait_ready_the_frame_has_the_windows_new_size",
        "test_at_125_percent_a_pane_one_pixel_wider_does_not_get_its_old_frame",
        "test_clear_is_clean_whenever_the_host_died",
        "test_close_then_anything",
        "test_parent_destroyed_then_anything",
        "test_reset_alone_recovers_from_a_dead_engine_and_a_fresh_host_renders",
        "test_the_closed_host_table_covers_every_public_call",
        "test_the_judge_knows_a_wrong_frame_when_it_sees_one",
        "test_the_offscreen_frame_then_show_is_refused",
        "test_the_raw_view_lies_in_a_collapsed_pane_and_the_judge_sees_it",
        "test_the_same_walk_where_a_small_screen_leaves_the_pane_beyond_the_edge",
        "test_the_supervised_watchdog_ends_the_deadlock",
        "test_the_truth_table_covers_every_guarded_order",
        "test_the_walk_judge_sees_what_it_is_for",
        "test_the_xcb_killer_dies_without_the_guard",
        "test_wait_ready_comes_back_when_the_window_goes_during_the_wait",
        "test_which_thread_renders_a_shown_window",
        "test_without_a_slot_on_scene_graph_error_qt_blocks_and_would_abort",
        "test_without_the_guard_the_process_dies",
    },
    "tests/integration/test_quick3d_render.py": set(),
    "tests/integration/test_quick3d_selftest.py": set(),
    "tests/integration/test_scene3d_ground_render.py": {
        "test_a_grab_a_cycle_is_what_grows_a_direct3d_window_that_presents_nothing",
        "test_a_grab_after_every_re_bake_does_not_grow_a_software_rasteriser",
        "test_one_small_edit_re_bakes_within_the_time_budget",
        "test_qt_said_nothing_wrong_during_the_keep_alive_runs",
        "test_the_leak_gate_sees_a_texture_list_that_only_grows",
        "test_the_process_does_not_grow_on_the_default_adapter_either",
        "test_twenty_full_re_bakes_do_not_grow_the_process",
        "test_twenty_full_re_bakes_hold_two_generations_of_textures_at_most",
    },
    "tests/integration/test_view3d_analysis_render.py": set(),
    "tests/integration/test_view3d_default_render.py": {
        "test_a_held_date_key_regrows_at_most_twice_a_second",
        "test_a_hundred_edits_after_the_first_frame_are_all_in_3d",
        "test_regrowing_the_same_plants_on_every_step_keeps_no_memory",
        "test_the_app_starts_with_no_engine_module_loaded",
        "test_the_first_3d_click_reaches_a_finished_frame_within_the_budget",
        "test_without_the_interval_every_step_regrows",
    },
    "tests/integration/test_view3d_foliage_render.py": {
        "test_backlit_leaves_show_no_stripes_on_high_and_ultra",
    },
    "tests/integration/test_view3d_looks_render.py": {
        "test_a_closed_deck_shows_soft_patches",
        "test_a_frame_on_the_software_adapter_builds_no_sky_step",
        "test_a_frame_on_the_software_adapter_costs_no_probe",
        "test_a_long_low_sun_shadow_has_no_stairs_no_lit_teeth_and_no_streaks",
        "test_distant_horizon_rows_reach_the_real_fog_distances",
        "test_dusk_fades_and_sunset_is_no_cliff",
        "test_far_plan_preserves_shadows_and_has_no_ao_line",
        "test_fog_meets_the_sky_at_every_preset_and_in_every_mood",
        "test_lawn_blades_do_not_add_dark_stubble_to_the_same_high_look",
        "test_night_is_under_a_quarter_of_noons_luminance_on_the_same_shot",
        "test_no_isolated_dark_pixel_speckle_and_the_gate_can_fire",
        "test_the_analysis_board_finds_its_probe_pin_on_the_built_world",
        "test_the_atmosphere_keeps_the_painted_night_and_draws_its_own_day",
        "test_the_atmospheres_low_band_is_as_bright_as_the_painted_skys",
        "test_the_board_runs_on_the_large_bench_plan",
        "test_the_clear_sky_never_darkens_on_the_way_down_to_the_horizon",
        "test_the_cloud_deck_meets_the_painted_horizon_without_a_band",
        "test_the_horizon_hue_seam_is_reported",
        "test_the_low_preset_does_not_alias_the_pickets",
        "test_the_plan_ground_meets_the_meadow_without_a_step",
        "test_the_production_board_runs_end_to_end_and_every_truth_row_is_green",
        "test_the_shadow_of_a_box_matches_the_2d_shadow_in_perspective_with_cascades",
        "test_the_sky_bands_leave_the_garden_as_it_was",
        "test_the_sky_draws_its_sun_at_the_solar_azimuth",
        "test_the_small_examples_fade_monotonically_through_twilight",
        "test_the_soak_sees_a_sky_that_is_not_released",
        "test_the_software_fallback_builds_no_light_probe_and_still_tells_the_truth",
        "test_the_wind_running_for_two_minutes_leaves_nothing_behind",
        "test_the_wind_soak_runs_the_default_steady_state",
        "test_the_winds_clock_on_the_real_render_loop",
        "test_toward_a_low_sun_the_haze_band_does_not_darken",
        "test_twenty_sun_changes_leave_no_sky_behind",
    },
    "tests/integration/test_view3d_night_render.py": {
        "test_a_new_moon_night_is_dark_but_readable",
        "test_lit_windows_glow_and_dark_ones_do_not",
        "test_stars_on_a_clear_night_and_fewer_under_a_bright_moon",
        "test_the_disc_shows_its_phase_on_the_side_of_the_sun",
        "test_the_meadow_stays_under_the_sky_every_night",
        "test_the_moon_turns_with_the_plans_north",
        "test_the_southern_moon_stands_in_the_north",
    },
    "tests/integration/test_view3d_selection_render.py": {
        "test_a_selection_reaches_the_real_engine_within_the_edit_budget",
        "test_every_judgeable_seeded_position_agrees",
        "test_in_the_full_main_window_every_walkers_key_walks_and_no_shortcut_fires",
        "test_walk_mode_in_the_real_workspace_borrows_the_camera_and_gives_it_back",
    },
    "tests/integration/test_view3d_workspace_render.py": {
        "test_a_pan_step_beside_the_live_3d_view_costs_at_most_1_3_times",
        "test_a_release_inside_the_pass_holds_on_a_real_device_too",
        "test_a_start_that_died_leaves_its_marker",
        "test_an_edit_is_in_a_finished_frame_within_50_ms_on_the_small_plan",
        "test_dedicated_gpu_memory_does_not_grow_with_the_rebuilds",
        "test_identical_reloads_re_admit_only_forged_plants_and_stay_flat",
        "test_model_churn_alone_stays_under_the_plain_leak_bound",
        "test_no_edit_moves_the_real_cameras_and_a_new_document_does_once",
        "test_the_app_closes_clean_when_3d_was_never_opened",
        "test_the_app_closes_clean_when_its_frames_are_paced_by_the_display",
        "test_the_app_closes_clean_with_3d_hidden_again",
        "test_the_app_closes_clean_with_3d_visible",
        "test_the_apps_shortcuts_work_while_the_3d_window_has_the_focus",
        "test_the_frozen_app_closes_clean_too",
        "test_the_large_plan_is_measured_and_not_judged",
        "test_the_next_start_is_in_compatibility_mode_and_says_so",
        "test_the_positive_control_fails_on_exactly_that_gate",
        "test_the_same_rebuilds_stay_under_the_bound_in_a_view_that_presents_nothing",
        "test_the_workspace_released_the_engines_caches_after_every_rebuild",
        "test_try_hardware_takes_effect_with_the_next_start",
        "test_twenty_rebuilds_of_the_engine_scene_stay_under_the_leak_bound",
        "test_webengine_renders_before_and_after_the_3d_host_exists",
        "test_what_a_readback_per_rebuild_costs_a_view_that_presents_nothing_is_reported",
        "test_what_the_soak_reads_without_the_release_is_reported",
        "test_without_532_dedicated_gpu_memory_would_stay_under_the_plain_leak_bound",
    },
}

PARALLEL: dict[str, set[str]] = {
    "tests/integration/test_agent_render_while_planned_render.py": {
        "test_an_agents_close_camera_has_its_own_plant_detail",
    },
    "tests/integration/test_built_materials_render.py": {
        "test_a_tiled_roof_reads_as_tiles",
        "test_a_wall_is_not_a_flat_slab",
        "test_every_pitched_roof_kind_reads_as_tiles",
        "test_no_material_repaints_or_washes_out_a_part_facing_a_low_sun",
        "test_the_glasshouse_stays_glass",
        "test_the_masks_find_every_class_of_the_row",
        "test_the_pond_s_morning_glint_does_not_clip",
        "test_the_roof_keeps_its_noon_colour",
        "test_the_trampoline_s_mat_stays_dark_and_its_pad_blue",
    },
    "tests/integration/test_capture_device_loss_render.py": {
        "test_a_capture_across_a_reported_device_loss_is_refused_and_the_host_goes_on",
    },
    "tests/integration/test_directors_cut_render.py": {
        "test_a_day_lapse_does_not_flicker_at_dawn_or_dusk",
        "test_a_grades_table_is_the_view_through_it_and_turns_nothing_red",
        "test_a_small_pane_has_its_1080p_saves_occlusion",
        "test_a_time_lapse_follows_the_clock_and_puts_it_back",
        "test_a_tour_writes_every_frame_and_leaves_the_view_where_it_was",
        "test_a_tours_frames_show_the_plants_as_the_view_would_from_there",
        "test_a_year_time_lapse_does_not_jump_at_the_clock_change",
        "test_the_panes_occlusion_is_measured_against_its_1080p_save",
    },
    "tests/integration/test_drape_legend_render.py": {
        "test_an_opaque_drape_shows_its_legend_colour",
        "test_decking_under_the_drape_reads_as_the_2d_maps_composite",
    },
    "tests/integration/test_living_garden_render.py": {
        "test_a_second_ambient_load_on_a_live_host_draws",
    },
    "tests/integration/test_meadow_render.py": set(),
    "tests/integration/test_plant_forge_flower_budget.py": {
        "test_a_plan_in_flower_stays_within_its_triangles",
    },
    "tests/integration/test_plant_forge_workspace.py": {
        "test_a_far_crop_and_a_dormant_bulb_render",
        "test_a_half_open_bloom_draws_about_half_the_flowers_and_their_shadow",
        "test_a_support_move_rejects_an_inflight_result_with_unchanged_plant_geometry",
        "test_background_forge_does_not_hold_the_gui_and_rejects_replaced_document",
        "test_cached_support_keeps_new_height_and_seed",
        "test_date_only_snapshot_reuses_support_discovery",
        "test_live_regrowth_never_downgrades_forged_tree_to_v0_silhouette",
        "test_season_only_scrub_updates_uniforms_without_rebuilding_or_uploading",
        "test_support_discovery_runs_on_the_background_thread",
        "test_toolbar_playback_holds_preset_defers_cache_release_and_skips_hidden_2d_shadows",
        "test_v0_replacement_invalidates_applied_forge_and_camera_requeues_lod",
        "test_workspace_render_flags_use_the_production_worker",
    },
    "tests/integration/test_quick3d_engine.py": {
        "test_a_real_plan_and_an_edit_session",
        "test_an_unknown_adapter_is_not_a_software_adapter",
        "test_the_edit_session_reaches_the_engine_as_minimal_changes",
        "test_the_engine_holds_exactly_what_the_recording_sink_would",
        "test_the_frame_shows_the_plan",
        "test_the_host_beside_the_2d_canvas_keeps_the_window_off_rhi_composition",
    },
    "tests/integration/test_quick3d_lifecycle.py": set(),
    "tests/integration/test_quick3d_render.py": {
        "test_a_broken_shader_fails_the_render",
        "test_a_broken_shader_in_a_shown_window_is_seen_by_the_judge",
        "test_a_clean_run_records_no_qt_warning",
        "test_a_faded_raised_lawn_ghosts_in_its_colour_not_white",
        "test_a_lit_top_face_has_the_radiance_the_sun_predicts",
        "test_a_mirrored_or_swapped_mapping_would_fail",
        "test_a_qml_error_fails_the_render",
        "test_a_raised_pool_shows_the_plans_water",
        "test_a_raised_solid_shows_the_items_own_fill",
        "test_a_shader_that_sways_at_rest_would_fail",
        "test_a_shown_window_draws_what_the_offscreen_frame_draws",
        "test_a_turned_non_square_box_lands_where_the_cpu_predicts",
        "test_adding_items_shows_them",
        "test_adversarial_points_are_judged_by_the_mesh_not_the_box",
        "test_an_engine_call_that_fails_mid_transaction_is_recovered_by_reset",
        "test_an_item_removed_and_added_again_renders_and_picks",
        "test_at_rest_a_vertex_with_full_wind_weight_is_where_its_mesh_puts_it",
        "test_each_side_camera_looks_at_the_face_it_claims",
        "test_east_is_right_and_north_is_up",
        "test_every_material_kind_renders_with_its_tint",
        "test_every_message_of_an_offscreen_frame_arrives_on_the_calling_thread",
        "test_explicit_flat_roof_shows_the_items_own_fill",
        "test_hide_and_show_brings_the_same_frame_back",
        "test_lit_and_shaded_faces_are_on_the_correct_sides",
        "test_no_builder_failed_in_any_offscreen_frame",
        "test_no_false_hit_on_empty_ground",
        "test_one_fill_picture_per_pattern_and_colour",
        "test_our_projection_agrees_with_the_engines",
        "test_pick_ten_of_ten_against_the_cpu_oracle",
        "test_remove_clears_the_item",
        "test_replace_geometry_changes_the_silhouette",
        "test_reset_then_the_same_items_again_renders_and_picks",
        "test_the_host_refuses_what_it_cannot_answer_truthfully",
        "test_the_run_names_its_graphics_device",
        "test_the_shadow_falls_where_the_2d_shadow_does",
        "test_the_wrong_rotation_sense_would_fail",
        "test_update_material_recolours_and_uploads_nothing",
        "test_update_transform_moves_the_pixels_and_uploads_nothing",
    },
    "tests/integration/test_quick3d_selftest.py": {
        "test_the_3d_selftest_draws_and_judges_the_selection_ring",
        "test_the_3d_selftest_fails_on_a_particle_shader_that_does_not_compile",
        "test_the_3d_selftest_fails_on_a_ring_shader_that_does_not_compile",
        "test_the_3d_selftest_fails_on_a_shader_that_does_not_compile",
        "test_the_3d_selftest_fails_when_the_ring_is_drawn_behind_its_item",
        "test_the_3d_selftest_fails_where_nothing_renders",
        "test_the_3d_selftest_passes_on_the_default_adapter",
        "test_the_3d_selftest_passes_without_a_gpu",
        "test_the_whole_selftest_command_passes",
    },
    "tests/integration/test_scene3d_ground_render.py": {
        "test_a_ground_that_arrives_over_several_passes_ends_as_the_same_ground",
        "test_a_re_textured_tile_keeps_its_picture",
        "test_a_real_plan_shows_its_baked_ground_in_the_engine",
        "test_bare_ground_in_tiles_is_the_bare_rectangles_colour",
        "test_clearing_the_scene_takes_the_tiles_with_it",
        "test_low_along_a_border_the_lawn_has_no_line",
        "test_no_line_along_a_tile_border",
        "test_one_small_edit_uploads_only_the_tiles_it_re_baked",
        "test_qt_said_nothing_wrong_while_the_ground_was_shown",
        "test_the_edit_is_seen_where_the_item_moved",
        "test_the_engine_shows_the_bake_north_up",
        "test_the_meadow_never_shows_through_the_plan",
        "test_the_offscreen_path_shows_the_baked_ground",
        "test_the_seam_gate_sees_a_gap_between_two_tiles",
        "test_the_seam_gate_sees_a_texture_that_repeats",
    },
    "tests/integration/test_view3d_analysis_render.py": {
        "test_a_faded_occluder_keeps_its_shadow",
        "test_a_faded_occluder_lets_the_ground_through",
        "test_a_screen_door_part_leaves_no_ao_ghost_at_medium",
        "test_cutaway_keeps_the_roofs_shadow",
        "test_cutaway_takes_the_roof_away_and_leaves_the_walls",
        "test_the_compass_points_north_up_the_truth_view",
        "test_the_hours_of_sun_drape_keeps_row_zero_in_the_south",
        "test_the_shade_darkens_in_every_mood_and_brightens_no_pixel",
        "test_the_shadow_drape_darkens_the_ground_towards_its_blue",
    },
    "tests/integration/test_view3d_default_render.py": set(),
    "tests/integration/test_view3d_foliage_render.py": {
        "test_a_crowns_shadow_moves_with_its_crown",
        "test_a_tree_sways_visibly_and_slowly_a_shrub_less_and_a_herb_barely",
        "test_at_rest_nothing_moves_and_the_woods_shader_shows_nothing",
        "test_foliage_capture_releases_the_native_window_before_process_exit",
        "test_the_motion_is_smooth_and_a_frame_index_is_a_picture",
    },
    "tests/integration/test_view3d_looks_render.py": {
        "test_a_sky_rebuilt_three_times_is_still_the_sky_after_the_old_ones_are_gone",
        "test_the_atmosphere_on_a_live_host_is_the_fresh_hosts_sky",
        "test_the_look_controller_on_a_real_host_through_a_day",
        "test_the_set_sun_probe_reaches_below_the_horizon_without_measuring_grass",
    },
    "tests/integration/test_view3d_night_render.py": set(),
    "tests/integration/test_view3d_selection_render.py": {
        "test_a_broken_ring_shader_is_heard_by_the_judge",
        "test_a_depth_tested_ring_would_be_hidden_in_a_walls_own_masonry",
        "test_a_real_click_in_the_3d_window_selects_on_the_canvas_what_the_ray_meets",
        "test_a_selection_change_creates_and_destroys_no_engine_object",
        "test_ctrl_and_shift_toggle_and_a_plain_click_replaces_in_the_real_window",
        "test_every_selected_item_has_its_ring_in_one_frame_and_the_others_none",
        "test_hiding_and_showing_the_real_view_keeps_the_walker",
        "test_no_selection_and_no_walk_resizes_the_real_view",
        "test_plainly_scaled_clip_z_hides_the_ring_on_opengl",
        "test_standing_against_a_wall_never_looks_through_it",
        "test_the_fullest_card_fits_its_place_in_the_desktops_font",
        "test_the_look_through_test_can_fail",
        "test_the_named_positions_are_picked_as_the_oracle_says",
        "test_the_ring_follows_a_moved_item_and_the_move_uploads_no_model_geometry",
        "test_the_ring_is_in_front_on_the_opengl_backend_too",
        "test_the_ring_is_the_canvas_selection_blue_on_screen",
        "test_the_ring_lies_on_the_footprint_outline_seen_from_above",
        "test_the_ring_of_a_plant_on_a_bed_is_at_the_beds_soil_height",
        "test_the_ring_of_the_clicked_item_is_in_the_workspaces_frame",
        "test_the_run_drew_with_no_qt_error_and_names_its_device",
        "test_the_walk_core_stops_the_walker_a_radius_from_the_masonry",
        "test_twenty_of_twenty_picks_agree_with_the_cpu_oracle",
        "test_what_lies_behind_a_hit_is_in_the_oracles_order",
        "test_with_nothing_selected_there_is_no_ring",
    },
    "tests/integration/test_view3d_workspace_render.py": set(),
}

#: A PARALLEL test whose comparison matches ``TIMING`` but measures no time, rate or
#: memory: ``path::test name`` -> (the exact comparisons that are structural, as their
#: ``ast.unparse`` text, why). Only those comparisons are exempt: another comparison in the
#: same test, also one that reuses the token, is still a finding.
STRUCTURAL_OK: dict[str, tuple[frozenset[str], str]] = {
    "tests/integration/test_built_materials_render.py::test_the_pond_s_morning_glint_does_not_clip":
        (frozenset({
            'peak >= 1.6 * float(np.median(water_luma))',
        }), "the median luma of the water"),
    "tests/integration/test_directors_cut_render.py::test_a_day_lapse_does_not_flicker_at_dawn_or_dusk":
        (frozenset({
            '0.3 < float(np.median(steps)) < 0.7',
        }), "the median step of the sun's elevation between frames, in degrees"),
    "tests/integration/test_directors_cut_render.py::test_a_tour_writes_every_frame_and_leaves_the_view_where_it_was":
        (frozenset({
            "stream['mbit_s'] > 0.0",
            "video['duration_ms'] == 2000",
        }), "the video's own duration (frames at 30 fps) and its bitrate, read from the file"),
    "tests/integration/test_quick3d_render.py::test_an_engine_call_that_fails_mid_transaction_is_recovered_by_reset":
        (frozenset({
            "reset['sink_items'] == []",
            "{name: pick['hit'] for name, pick in after['picks'].items()} == {'a': 'a', 'b': 'b', 'c': 'c', 'd': 'd'}",
        }), "items are dictionary views and the sink's item list"),
    "tests/integration/test_quick3d_render.py::test_every_material_kind_renders_with_its_tint":
        (frozenset({
            "info['items'] == 6",
        }), "items counts the scenario's items"),
    "tests/integration/test_scene3d_ground_render.py::test_the_offscreen_path_shows_the_baked_ground":
        (frozenset({
            "whole['items'] == 98",
        }), "items counts the plan's records in the frame"),
    "tests/integration/test_scene3d_ground_render.py::test_low_along_a_border_the_lawn_has_no_line":
        (frozenset({
            "dips['ground_seams'] < 4.0",
        }), "ground_seams names the seam scenario; the value is a luma dip"),
    "tests/integration/test_scene3d_ground_render.py::test_bare_ground_in_tiles_is_the_bare_rectangles_colour":
        (frozenset({
            "seams['bare_rectangle']['ground_tiled'] is False",
            "seams['bare_rectangle']['tiles_in_scene'] == 0",
            "seams['bare_tiles']['ground_tiled'] is True",
            "seams['bare_tiles']['tiles_in_scene'] == 6",
        }), "seams is the seam scenario's answers: tile counts and flags"),
    "tests/integration/test_view3d_foliage_render.py::test_at_rest_nothing_moves_and_the_woods_shader_shows_nothing":
        (frozenset({
            "max(still_data[subject]['fps30']['change']) == 0.0",
        }), "fps30 names the 30 fps frame-index series: the driver steps a clock, no rate"),
    "tests/integration/test_view3d_foliage_render.py::test_the_motion_is_smooth_and_a_frame_index_is_a_picture":
        (frozenset({
            'freqs > fps / 3.0',
            'power[freqs > fps / 3.0].sum() <= 0.01 * power.sum()',
        }), "fps is the frame-index rate the driver steps, not a measured frame rate"),
    "tests/integration/test_view3d_selection_render.py::test_a_real_click_in_the_3d_window_selects_on_the_canvas_what_the_ray_meets":
        (frozenset({
            'len(items) >= 10',
        }), "items is the set of picked plan items"),
}


# ── the checker ──────────────────────────────────────────────────────────────


def render_tier_files(root: Path = REPO) -> dict[str, str]:
    """Each test file that imports ``render_tier`` or ``render_tier_skip_reason`` from the
    support module (at any depth: some import it inside the test), path -> source."""
    found = {}
    for path in sorted(root.glob("tests/**/test_*.py")):
        source = path.read_text(encoding="utf-8")
        if is_render_tier(source):
            found[path.relative_to(root).as_posix()] = source
    return found


def is_render_tier(source: str) -> bool:
    return any(isinstance(node, ast.ImportFrom) and node.module == SUPPORT
               and TIER_NAMES & {alias.name for alias in node.names}
               for node in ast.walk(ast.parse(source)))


def _marks(expression: ast.AST | None) -> set[str]:
    """The marker names an expression applies: ``pytest.mark.<name>`` (called or not, also
    inside ``pytest.param(marks=…)``) and ``render_alone(…)``."""
    found: set[str] = set()
    if expression is None:
        return found
    for node in ast.walk(expression):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute)
                and node.value.attr == "mark"):
            found.add(node.attr)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == "render_alone":
            found.add("render_alone")
    return found


def _pytestmark(body: list[ast.stmt]) -> ast.AST | None:
    for statement in body:
        if isinstance(statement, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "pytestmark"
                for target in statement.targets):
            return statement.value
    return None


def _tests(tree: ast.Module) -> Iterator[tuple[ast.FunctionDef, set[str]]]:
    """Each test function with the marks of its module and its class (not its own)."""
    module = _marks(_pytestmark(tree.body))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            yield node, module
        elif isinstance(node, ast.ClassDef):
            inherited = module | _marks(_pytestmark(node.body))
            for decorator in node.decorator_list:
                inherited |= _marks(decorator)
            for member in node.body:
                if isinstance(member, ast.FunctionDef) and member.name.startswith("test_"):
                    yield member, inherited


def _alone_in_a_param(test: ast.FunctionDef) -> bool:
    """``pytest.param(..., marks=render_alone(...))``: the other cases would run in phase A
    while the guard credited the whole function as ALONE."""
    for decorator in test.decorator_list:
        for node in ast.walk(decorator):
            is_param = (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == "param")
            if is_param and any("render_alone" in _marks(keyword.value)
                                for keyword in node.keywords if keyword.arg == "marks"):
                return True
    return False


def _own_marks(test: ast.FunctionDef) -> set[str]:
    found: set[str] = set()
    for decorator in test.decorator_list:
        found |= _marks(decorator)
    return found


def _tokens(compare: ast.Compare) -> Iterator[str]:
    """The names, attributes and string constants of a comparison (f-string parts too)."""
    for node in ast.walk(compare):
        if isinstance(node, ast.Name):
            yield node.id
        elif isinstance(node, ast.Attribute):
            yield node.attr
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value


def timing_tokens(test: ast.FunctionDef) -> list[str]:
    """The ``TIMING`` tokens of every comparison inside an ``assert`` of the test."""
    hits = []
    for node in ast.walk(test):
        if isinstance(node, ast.Assert):
            for compare in ast.walk(node.test):
                if isinstance(compare, ast.Compare):
                    hits += [token for token in _tokens(compare) if TIMING.search(token)]
    return hits


def timing_comparisons(test: ast.FunctionDef) -> dict[str, set[str]]:
    """Each comparison inside an ``assert`` of the test that has a ``TIMING`` token, as its
    source text (``ast.unparse``) -> those tokens. An exemption names the comparison, so a
    second comparison that reuses the token is still a finding."""
    found: dict[str, set[str]] = {}
    for node in ast.walk(test):
        if isinstance(node, ast.Assert):
            for compare in ast.walk(node.test):
                if isinstance(compare, ast.Compare):
                    tokens = {token for token in _tokens(compare) if TIMING.search(token)}
                    if tokens:
                        found.setdefault(ast.unparse(compare), set()).update(tokens)
    return found


def problems(sources: Mapping[str, str], alone: Mapping[str, set[str]],
             parallel: Mapping[str, set[str]],
             structural_ok: Mapping[str, tuple[frozenset[str], str]]) -> list[str]:
    """Everything that disagrees between the files, the two lists and the marks."""
    found = []
    for name in sorted((set(alone) | set(parallel)) - set(sources)):
        found.append(f"1: {name} is declared but is not a render-tier file")
    for path, source in sources.items():
        if path not in alone or path not in parallel:
            found.append(f"1: {path} is a render-tier file with no entry in ALONE and PARALLEL")
            continue
        both = alone[path] & parallel[path]
        if both:
            found.append(f"1: {path}: in ALONE and in PARALLEL: {sorted(both)}")
        tests = list(_tests(ast.parse(source)))
        names = [test.name for test, _ in tests]
        if len(names) != len(set(names)):
            found.append(f"1: {path}: two tests share a name")
        missing = set(names) - alone[path] - parallel[path]
        stale = (alone[path] | parallel[path]) - set(names)
        if missing:
            found.append(f"1: {path}: not declared ALONE or PARALLEL: {sorted(missing)}")
        if stale:
            found.append(f"1: {path}: declared but not a test: {sorted(stale)}")
        for test, inherited in tests:
            marks = inherited | _own_marks(test)
            where = f"{path}::{test.name}"
            if _alone_in_a_param(test):
                found.append(f"2: {where} marks one parametrised case render_alone; mark the test")
            if test.name in alone[path] and "render_alone" not in marks:
                found.append(f"2: {where} is ALONE without the render_alone mark")
            if test.name in parallel[path] and "render_alone" in marks:
                found.append(f"2: {where} is PARALLEL but has the render_alone mark")
            if marks & {"perf", "soak"} and test.name not in alone[path]:
                found.append(f"3: {where} has {sorted(marks & {'perf', 'soak'})} and is not ALONE")
            if test.name in parallel[path]:
                comparisons = timing_comparisons(test)
                allowed = structural_ok.get(where, (frozenset(), ""))[0]
                for text in sorted(set(comparisons) - allowed):
                    found.append(f"4: {where} is PARALLEL and compares "
                                 f"{sorted(comparisons[text])} in `{text}`")
                for text in sorted(allowed - set(comparisons)):
                    found.append(f"4: STRUCTURAL_OK allows `{text}` for {where}, "
                                 "which it no longer compares")
    for name in structural_ok:
        path, _, test_name = name.partition("::")
        if test_name not in parallel.get(path, set()):
            found.append(f"4: STRUCTURAL_OK names {name}, which is not a PARALLEL test")
    return found


# ── the gates ────────────────────────────────────────────────────────────────


@pytest.mark.guard
def test_every_render_tier_test_is_declared_and_marked_as_declared() -> None:
    """Tests 1 to 4 of #1052 against the repository."""
    sources = render_tier_files()
    assert len(sources) >= 20, sorted(sources)   # the discovery itself still works
    assert "tests/unit/test_quick3d_packaging.py" not in sources, "a unit test only reads the name"
    found = problems(sources, ALONE, PARALLEL, STRUCTURAL_OK)
    assert not found, "\n".join(found)


def test_the_lists_say_how_much_runs_alone() -> None:
    """A tripwire on the totals the issue records, so a large reclassification is seen."""
    alone = sum(map(len, ALONE.values()))
    parallel = sum(map(len, PARALLEL.values()))
    assert (alone, parallel) == (ALONE_COUNT, PARALLEL_COUNT), (alone, parallel)


ALONE_COUNT, PARALLEL_COUNT = 141, 145


# ── controls: each check fires on a planted violation ───────────────────────

_HEAD = (
    "import pytest\n"
    f"from {SUPPORT} import render_alone, render_tier\n"
    "pytestmark = render_tier\n"
)
_CLEAN = _HEAD + (
    "def test_draws(run):\n    assert run['pixels'] > 20\n"
    "@render_alone('asserts a time')\n"
    "def test_fast(run):\n    assert run['edit_ms'] < 50\n"
)
_FILE = "tests/integration/test_planted_render.py"


def _check(source: str, alone: set[str], parallel: set[str],
           structural_ok: Mapping[str, tuple[frozenset[str], str]] | None = None) -> list[str]:
    return problems({_FILE: source}, {_FILE: alone}, {_FILE: parallel}, structural_ok or {})


def test_the_planted_clean_file_passes() -> None:
    assert _check(_CLEAN, {"test_fast"}, {"test_draws"}) == []
    assert is_render_tier(_CLEAN)
    assert not is_render_tier("from tests.integration import quick3d_render_support as s\n"
                              "def test_reason():\n    assert s.render_tier_skip_reason()\n")


def test_control_1_an_undeclared_test_fails() -> None:
    source = _CLEAN + "def test_new(run):\n    assert run['ok']\n"
    found = _check(source, {"test_fast"}, {"test_draws"})
    assert any(line.startswith("1:") and "test_new" in line for line in found), found
    found = problems({_FILE: _CLEAN}, {}, {}, {})
    assert any(line.startswith("1:") and "no entry" in line for line in found), found
    found = _check(_CLEAN, {"test_fast", "test_gone"}, {"test_draws"})
    assert any(line.startswith("1:") and "test_gone" in line for line in found), found


def test_control_2_a_mark_that_disagrees_fails() -> None:
    found = _check(_CLEAN, {"test_fast", "test_draws"}, set())
    assert any(line.startswith("2:") and "test_draws is ALONE" in line for line in found), found
    found = _check(_CLEAN, set(), {"test_fast", "test_draws"})
    assert any(line.startswith("2:") and "test_fast is PARALLEL" in line for line in found), found
    # a module-wide mark counts for every test of the file, and a class-wide one for its class
    whole = _CLEAN.replace("pytestmark = render_tier",
                           "pytestmark = [*render_tier, render_alone('x')]")
    assert _check(whole, {"test_fast", "test_draws"}, set()) == []
    in_class = _HEAD + ("class TestA:\n    pytestmark = render_alone('x')\n"
                        "    def test_m(self, run):\n        assert run['ok']\n")
    assert _check(in_class, {"test_m"}, set()) == []
    decorated = _HEAD + ("@render_alone('x')\nclass TestB:\n"
                         "    def test_m(self, run):\n        assert run['ok']\n")
    assert _check(decorated, {"test_m"}, set()) == []
    assert any(line.startswith("2:") for line in _check(decorated, set(), {"test_m"}))
    in_param = _HEAD + ("@pytest.mark.parametrize('x', "
                        "[1, pytest.param(2, marks=render_alone('x'))])\n"
                        "def test_p(run, x):\n    assert run['ok']\n")
    found = _check(in_param, {"test_p"}, set())
    assert any("parametrised case" in line for line in found), found


def test_control_3_a_perf_or_soak_test_outside_alone_fails() -> None:
    for marker in ("perf", "soak"):
        source = _HEAD + f"@pytest.mark.{marker}\ndef test_bound(run):\n    assert run['ok']\n"
        found = _check(source, set(), {"test_bound"})
        assert any(line.startswith("3:") and marker in line for line in found), (marker, found)
    in_param = _HEAD + ("@pytest.mark.parametrize('x', [pytest.param(1, marks=pytest.mark.perf)])\n"
                        "def test_bound(run, x):\n    assert run['ok']\n")
    assert any(line.startswith("3:") for line in _check(in_param, set(), {"test_bound"}))


def test_control_4_an_exemption_covers_its_comparison_not_its_token() -> None:
    """A tour's ``video['duration_ms'] == 2000`` is the file's own length; a bound on the same
    key of another dictionary beside it is a time, and the exemption must not cover it."""
    source = _HEAD + "def test_tour(run):\n    video = run['video']\n    assert video['duration_ms'] == 2000\n"
    allowed = {f"{_FILE}::test_tour": (frozenset({"video['duration_ms'] == 2000"}), "its length")}
    assert _check(source, set(), {"test_tour"}, allowed) == []
    planted = source + "    assert result['duration_ms'] < 50\n"
    found = _check(planted, set(), {"test_tour"}, allowed)
    assert any(line.startswith("4:") and "result['duration_ms'] < 50" in line for line in found), found


def test_control_4_a_timing_assert_in_a_parallel_test_fails() -> None:
    for body in ("assert run['edit_ms'] < 50", "assert timing['p95'] <= 50.0",
                 "assert data['mb_per_cycle'] < 1", "assert out[f'wait_{key}_s'] < 1.0",
                 "assert stall_ms < 4000", "assert np.median(steps) < 0.7"):
        source = _HEAD + f"def test_quick(run):\n    {body}\n"
        found = _check(source, set(), {"test_quick"})
        assert any(line.startswith("4:") for line in found), (body, found)
        texts = frozenset(timing_comparisons(next(_tests(ast.parse(source)))[0]))
        allowed = {f"{_FILE}::test_quick": (texts, "a planted reason")}
        assert _check(source, set(), {"test_quick"}, allowed) == []
        # the exemption covers those tokens only: a second, real time bound is still caught
        planted = source + "    assert result['elapsed_ms'] < 50\n"
        found = _check(planted, set(), {"test_quick"}, allowed)
        assert any(line.startswith("4:") and "elapsed_ms" in line for line in found), found
    # not a comparison, or not a timing word: no finding
    for body in ("assert run['taken_size'] == run['size']", "assert run['changed_share'] < 0.1",
                 "assert run['settled']"):
        source = _HEAD + f"def test_plain(run):\n    {body}\n"
        assert _check(source, set(), {"test_plain"}) == [], body
    stale = _check(_CLEAN, {"test_fast"}, {"test_draws"}, {f"{_FILE}::test_elsewhere": (frozenset({"x['a_ms'] < 1"}), "gone")})
    assert any(line.startswith("4:") and "test_elsewhere" in line for line in stale), stale
