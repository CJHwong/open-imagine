"""FLUX.3 Klein memory estimate on the Mac, without the engine."""

import pytest

from studio.l3_interface_adapters.gateways.image.mlx.flux_3_klein.memory_estimate import MARGIN_GIB, estimate_peak_gib
from tests.support.memory_estimates import calibrated_mac_estimate_platform as calibrated_mac_estimate_platform
from tests.support.memory_estimates import encoded_png
from tests.support.memory_estimates import estimate as catalog_estimate
from tests.support.memory_estimates import estimate_peak_gib as catalog_peak


def reference(width=1024, height=1024):
    return {"png_base64": encoded_png(width, height)}


def flux3(mode="generate", **options):
    return estimate_peak_gib({"kind": "image", "backend": "flux_3_klein", "mode": mode, **options})


# The highest 2026-12-06 headroom drop of each clean case. The estimate covers it before the
# margin and stays within 6 GiB of it.
@pytest.mark.parametrize(
    ("mode", "options", "measured"),
    (
        ("generate", {"size": "512x512"}, 21.89),
        ("generate", {"size": "768x768"}, 28.59),
        ("edit", {"size": "512x512", "references": [reference()]}, 26.63),
    ),
)
def test_the_estimate_covers_every_clean_row(mode, options, measured):
    estimate = flux3(mode, **options)

    assert estimate is not None and measured < estimate - MARGIN_GIB and estimate < measured + 6


@pytest.mark.parametrize(
    ("size", "expected"),
    (("512x512", 23.5), ("432x768", 30.2), ("768x432", 30.2), ("1024x576", 30.2), ("768x768", 30.2)),
)
def test_a_generate_takes_the_stair_of_its_output_area(size, expected):
    assert flux3(size=size) == expected


def test_a_reference_in_generate_takes_the_reference_stair():
    """The child picks the edit variant whenever a reference is present."""
    assert flux3("generate", size="512x512", references=[reference()]) == 28.3
    assert flux3("generate", size="768x768", references=[reference()]) is None


def test_match_follows_the_first_reference():
    assert flux3("edit", size="match", references=[reference(512, 512)]) == 28.3
    assert flux3("edit", size="match", references=[reference(1024, 768)]) is None


@pytest.mark.parametrize(
    ("mode", "options"),
    (
        ("edit", {"size": "1024x1024", "references": [reference(), reference()]}),
        ("edit", {"size": "512x512", "references": [reference(), reference()]}),
        ("generate", {"size": "1024x1024"}),
        ("generate", {"size": "1280x720"}),
        ("generate", {"size": "match"}),
        ("edit", {"size": "1024x1024", "references": [reference()]}),
        ("edit", {"size": "512x512", "references": [reference(1025, 1024)]}),
        ("edit", {"size": "1024x1024"}),
        ("generate", {"size": "1328x1328"}),
        ("generate", {"size": "bad"}),
        ("generate", {"size": "512x512", "loras": [{"id": "style"}]}),
        ("generate", {"size": "512x512", "mask": True}),
        ("edit", {"size": "512x512", "references": [reference()], "each_reference": True}),
        ("upscale", {"size": "512x512"}),
        ("edit", {"size": "512x512", "references": "not json"}),
    ),
)
def test_an_unmeasured_request_has_no_estimate(mode, options):
    assert flux3(mode, **options) is None


def test_the_steps_do_not_move_the_estimate():
    assert flux3(size="512x512", steps=50) == flux3(size="512x512", steps=1)


def test_the_catalog_answers_for_flux3_on_the_calibrated_mac():
    assert catalog_estimate("image", "flux_3_klein", size="512x512") == 23.5


def test_a_mixed_batch_takes_the_peak_of_its_measured_items():
    """The 1024 item has no estimate, so admission reports the batch as unmeasured, and the 512
    figure can only refuse it, never certify it."""
    payload = {"kind": "image", "backend": "flux_3_klein", "items": [{"size": "512x512"}, {"size": "1024x1024"}]}

    assert catalog_peak(payload, 64) == 23.625
