"""One filter for the tests that need the MLX stack.

The suite runs on macOS because mflux and mlx-vlm install only there. The CUDA machine
has no MLX, and a test that reaches an engine then stops on an import instead of
reporting something about the product: 43 tests did exactly that on 2026-11-17.

So when the stack is missing, a ModuleNotFoundError for one of its packages is a skip.
When it is present, the same error is a real fault, and the test fails as it should.
"""

import importlib.util

import pytest

MLX_STACK = ("mlx", "mlx_vlm", "mflux")
MLX_INSTALLED = all(importlib.util.find_spec(name) is not None for name in MLX_STACK)
MISSING_REASON = "needs the MLX stack, which installs on macOS only"

# The Mac-engine tests drive the MLX provider directly. The model-only ids share their
# package with the CUDA build, so a CUDA host cannot reach the MLX build by id. The Mac
# suite covers these; the CUDA host skips them.
MLX_ONLY_TESTS = {
    "test_composite_model_catalog_gateway.py": {
        "test_both_ltx_providers_recognize_their_own_rewriter_output",
        "test_h3_lora_configuration_does_not_inherit_ltx_engine_rules",
    },
    "test_engines.py": {
        "test_a_machine_without_mlx_is_refused_by_name",
        "test_the_stub_still_builds_where_mlx_is_missing",
        "test_the_turbo_and_video_stubs_build_without_weights_or_mlx",
        "test_the_turbo_stub_builds_where_mlx_cannot_be_imported_at_all",
        "test_the_stub_still_offers_every_model_on_a_host_with_no_engine",
    },
    "test_main.py": {
        "test_a_missing_setting_is_named",
        "test_the_viggle_backend_is_built_from_its_own_settings",
        "test_the_viggle_backend_cannot_be_built_without_its_adapter_path",
        "test_official_turbo_backend_is_built_from_its_local_weight_directory",
        "test_official_turbo_needs_a_local_weight_directory_setting",
        "test_the_two_mlx_packs_are_separate_video_backends",
        "test_a_pack_without_its_model_setting_fails_when_it_runs",
        "test_drama_builder_keeps_the_engine_environment_separate",
        "test_a_qwen_backend_offers_the_loras_of_its_section",
        "test_a_lora_that_names_a_mode_the_model_lacks_stops_the_start",
        "test_a_flux_style_backend_refuses_a_lora_table",
        "test_krea2_refuses_a_quantize_it_would_ignore",
        "test_krea2_takes_no_quantize_or_its_own_eight",
        "test_minimax_h3_image_refuses_a_quantize_it_would_ignore",
        "test_minimax_h3_image_takes_no_quantize_or_its_own_eight",
        "test_minimax_h3_image_names_a_missing_model_dir",
        "test_a_video_backend_offers_the_loras_of_its_own_section",
        "test_the_rewriter_is_quantized_as_its_backend_section_says",
        "test_a_rewrite_quantize_mlx_cannot_load_is_named_at_start",
        "test_the_viggle_backend_offers_the_same_prompt_rewriters",
    },
    "test_music.py": {
        "test_music_config_and_worker_environment",
        "test_mlx_q8_config_selects_an_isolated_native_worker",
    },
}


@pytest.hookimpl
def pytest_collection_modifyitems(config, items):
    if MLX_INSTALLED:
        return
    skip = pytest.mark.skip(MISSING_REASON)
    for item in items:
        path = str(item.fspath).rsplit("/", 1)[-1]
        if item.name.split("[")[0] in MLX_ONLY_TESTS.get(path, ()):
            item.add_marker(skip)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    try:
        return (yield)
    except ModuleNotFoundError as error:
        package = (error.name or "").partition(".")[0]
        if MLX_INSTALLED or package not in MLX_STACK:
            raise
        pytest.skip(f"{MISSING_REASON} (no {package})")
