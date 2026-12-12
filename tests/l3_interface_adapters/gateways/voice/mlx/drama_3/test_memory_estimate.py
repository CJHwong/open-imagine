"""Memory estimation and admission regression coverage, without engines."""

import base64
import io

import numpy as np
import pytest
import soundfile

from studio.l3_interface_adapters.gateways.memory import catalog_memory_estimate_gateway as memory_catalog
from studio.l3_interface_adapters.gateways.voice.mlx.drama_3.memory_estimate import estimate_peak_gib as drama_peak
from tests.support.memory_estimates import admission_for as admission_for
from tests.support.memory_estimates import calibrated_mac_estimate_platform as calibrated_mac_estimate_platform
from tests.support.memory_estimates import encoded_png as encoded_png
from tests.support.memory_estimates import estimate as estimate
from tests.support.memory_estimates import estimate_peak_gib as estimate_peak_gib
from tests.support.memory_estimates import json_list_reference as json_list_reference


def test_drama_uses_the_measured_mac_peak_and_prompt_length(monkeypatch):
    monkeypatch.setattr(memory_catalog.sys, "platform", "darwin")

    assert estimate("voice", "drama_3", text="") == pytest.approx(43.8)
    assert estimate("voice", "drama_3", prompt="word") > estimate("voice", "drama_3", text="")


@pytest.mark.parametrize("payload", ({"mode": "clone"}, {"reference": {"wav_base64": "audio"}}, {"text": 7}))
def test_drama_fails_closed_for_references_modes_or_bad_text(payload):
    assert estimate("voice", "drama_3", **payload) is None


def reference(seconds, rate=16000):
    buffer = io.BytesIO()
    soundfile.write(buffer, np.zeros(int(seconds * rate), dtype=np.float32), rate, format="WAV")
    return {"name": "speaker.wav", "wav_base64": base64.b64encode(buffer.getvalue()).decode("ascii")}


def test_a_clone_with_a_measured_reference_takes_the_generate_peak():
    """Clones with 5 and 15 second references measured 40.96 and 42.24 GiB."""
    generate = drama_peak({"mode": "generate", "text": "Hello there."})

    assert drama_peak({"mode": "clone", "text": "Hello there.", "reference": reference(15)}) == generate
    assert generate is not None and generate > 42.24


def test_a_clone_past_the_measured_reference_has_no_estimate():
    assert drama_peak({"mode": "clone", "text": "Hello there.", "reference": reference(16)}) is None
    assert drama_peak({"mode": "clone", "text": "Hello there."}) is None
    assert drama_peak({"mode": "generate", "text": "Hello.", "reference": reference(5)}) is None


# The largest of each Mac row set: the free-memory drop of 2026-11-12, and the footprint
# ledger of 2026-12-08, which counts compressed pages at full size. The figure sits 1.5 GiB
# above them, so admission needs 51.8 GiB free for a short script.
@pytest.mark.parametrize(
    ("payload", "measured"),
    (
        ({"mode": "generate", "text": "x" * 50}, 41.60),
        ({"mode": "generate", "text": "x" * 2000}, 41.52),
        ({"mode": "clone", "text": "x" * 50, "reference": reference(15)}, 42.24),
        ({"mode": "clone", "text": "x" * 50, "reference": reference(15)}, 42.11),
        ({"mode": "clone", "text": "x" * 50, "reference": reference(5)}, 41.42),
    ),
)
def test_drama_covers_every_mac_row_by_the_margin(payload, measured):
    figure = drama_peak(payload)

    assert figure is not None and measured + 1.5 <= figure < measured + 3.0
