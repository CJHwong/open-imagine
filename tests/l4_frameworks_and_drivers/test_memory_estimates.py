"""Memory estimation and admission regression coverage, without engines."""

import pytest

from studio.l3_interface_adapters.api.resource_admission import GIB
from studio.l3_interface_adapters.gateways.memory import catalog_memory_estimate_gateway as memory_catalog
from tests.support.memory_estimates import admission_for as admission_for
from tests.support.memory_estimates import calibrated_mac_estimate_platform as calibrated_mac_estimate_platform
from tests.support.memory_estimates import encoded_png as encoded_png
from tests.support.memory_estimates import estimate as estimate
from tests.support.memory_estimates import estimate_peak_gib as estimate_peak_gib
from tests.support.memory_estimates import json_list_reference as json_list_reference


def test_supported_default_workflows_keep_their_declared_bounds():
    image = estimate_peak_gib(
        {
            "kind": "image",
            "backend": "qwen_image_2_1_turbo",
            "mode": "generate",
            "size": "512x512",
        },
        64,
    )
    video = estimate_peak_gib(
        {
            "kind": "video",
            "backend": "ltx_2_5",
            "mode": "generate",
            "width": 384,
            "height": 384,
            "num_frames": 25,
        },
        64,
    )

    assert image == pytest.approx(32.5, abs=0.1)
    assert video == 23.6


def test_batch_estimate_uses_the_largest_item_and_output_reserve():
    result = estimate_peak_gib(
        {
            "kind": "image",
            "backend": "qwen_image_2_1_turbo",
            "items": [{"size": "512x512"}, {"size": "768x768"}],
        },
        64,
    )

    # 768 x 768 takes 41.7 GiB and 512 x 512 32.5, so the larger item decides.
    assert result == pytest.approx(41.825, abs=0.01)


def test_disabled_policy_allows_a_batch_that_exceeds_known_memory_limits():
    payload = {
        "kind": "image",
        "backend": "qwen_image_2_1_turbo",
        "items": [
            {"mode": "edit", "resolution": "512", "references": [encoded_png(512, 512)], "loras": [{"id": "x"}]},
            {"mode": "generate", "size": "1024x1024"},
        ],
    }

    assert estimate_peak_gib(payload, 64) == pytest.approx(52.125)
    assert admission_for(lambda: (64 * GIB, GIB), enabled=False)(payload) is None


@pytest.mark.parametrize("items", ([], ["bad"], [{"size": "not-a-size"}]))
def test_batch_estimate_fails_closed_for_empty_or_unmeasured_items(items):
    assert estimate_peak_gib({"kind": "image", "backend": "qwen_image_2_1_turbo", "items": items}, 64) is None


@pytest.mark.parametrize(
    ("kind", "backend"),
    (
        ("image", "other-image"),
        ("video", "other-video"),
        ("voice", "other-voice"),
        ("music", "other-music"),
        ("other", "qwen_image_2_1_turbo"),
    ),
)
def test_unmeasured_backends_and_kinds_fail_closed(kind, backend):
    assert estimate(kind, backend) is None


@pytest.mark.parametrize(
    "payload",
    (
        {"kind": "image", "backend": "qwen_image_2_1_turbo", "size": "512x512"},
        {"kind": "video", "backend": "ltx_2_5", "width": 384, "height": 384, "num_frames": 25},
        {"kind": "video", "backend": "minimax_h3", "width": 512, "height": 288, "num_frames": 73},
        {"kind": "voice", "backend": "drama_3", "text": "hello"},
        {"kind": "music", "backend": "yue_2", "style": "piano"},
    ),
)
@pytest.mark.parametrize(
    ("platform", "total_memory_gib"),
    (("linux", 64), ("darwin", 128), ("darwin", 32)),
)
def test_all_mode_estimates_fail_closed_outside_the_calibrated_mac_setup(
    monkeypatch, payload, platform, total_memory_gib
):
    monkeypatch.setattr(memory_catalog.sys, "platform", platform)

    result = estimate_peak_gib(payload, total_memory_gib)

    assert result is None


def test_the_spark_catalog_answers_only_on_the_calibrated_linux_host(monkeypatch):
    from studio.l3_interface_adapters.gateways.model_catalog import registry
    from studio.l3_interface_adapters.gateways.model_catalog.registry import SPARK_TOTAL_MEMORY_GIB
    from studio.l3_interface_adapters.gateways.voice.cuda.auk_base import construction as auk_base_construction

    monkeypatch.setattr(memory_catalog.sys, "platform", "linux")
    monkeypatch.setattr(registry, "integrated_memory", lambda: True)
    monkeypatch.setattr(auk_base_construction, "integrated_memory", lambda: True)
    image = {"kind": "image", "backend": "qwen_image_2_1_turbo", "mode": "generate", "size": "512x512"}
    video = {
        "kind": "video",
        "backend": "minimax_h3",
        "mode": "generate",
        "width": 512,
        "height": 288,
        "num_frames": 124,
    }
    voice = {"kind": "voice", "backend": "auk_base", "mode": "design", "seconds": 4}

    assert estimate_peak_gib(image, SPARK_TOTAL_MEMORY_GIB) == 44.9
    assert estimate_peak_gib(video, SPARK_TOTAL_MEMORY_GIB) == 71.8
    assert estimate_peak_gib(voice, SPARK_TOTAL_MEMORY_GIB) == 20.7
    assert estimate_peak_gib(image, 64.0) is None


def test_a_linux_host_whose_gpu_has_its_own_memory_takes_no_spark_figure(monkeypatch):
    from studio.l3_interface_adapters.gateways.model_catalog import registry
    from studio.l3_interface_adapters.gateways.model_catalog.registry import SPARK_TOTAL_MEMORY_GIB

    monkeypatch.setattr(memory_catalog.sys, "platform", "linux")
    monkeypatch.setattr(registry, "integrated_memory", lambda: False)
    image = {"kind": "image", "backend": "qwen_image_2_1_turbo", "mode": "generate", "size": "512x512"}

    assert estimate_peak_gib(image, SPARK_TOTAL_MEMORY_GIB) is None


def test_the_mac_catalog_answers_only_on_the_measured_machine(monkeypatch):
    payload = {"kind": "image", "backend": "qwen_image_2_1_turbo", "mode": "generate", "size": "512x512"}

    monkeypatch.setattr(memory_catalog, "_machine_name", lambda: "Apple M5 Pro")
    assert estimate_peak_gib(payload, 64) is not None

    monkeypatch.setattr(memory_catalog, "_machine_name", lambda: "Apple M1 Max")
    assert estimate_peak_gib(payload, 64) is None


def test_the_mac_catalog_does_not_answer_for_an_unregistered_backend():
    payload = {"kind": "music", "backend": "yue_2_nvfp4", "mode": "generate"}

    assert estimate_peak_gib(payload, 64) is None
