"""Base AuK on CUDA takes the base identity, weights and slower estimate."""

from unittest.mock import Mock

import pytest

from studio.l1_entities.errors import InvalidJob
from studio.l3_interface_adapters.gateways.voice.auk_runtime.auk_cuda_child import (
    ENCODER_REPO,
    VARIANTS,
)
from studio.l3_interface_adapters.gateways.voice.auk_runtime.auk_cuda_child import (
    ENCODER_REVISION as CHILD_ENCODER_REVISION,
)
from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_capabilities, auk_cuda_capabilities
from studio.l3_interface_adapters.gateways.voice.cuda.auk_base.storage_assets import (
    AUK_MODEL,
    AUK_REVISION,
    ENCODER_MODEL,
    ENCODER_REVISION,
    storage_assets,
)


def test_the_cuda_backend_keeps_the_base_modes_but_takes_its_own_identity():
    cuda, base = auk_cuda_capabilities("base"), auk_capabilities("base")
    assert (cuda.backend_id, cuda.name, cuda.badge) == ("auk_base", "AuK", "bf16")
    assert [(m.id, m.min_references, m.max_references) for m in cuda.modes] == [
        (m.id, m.min_references, m.max_references) for m in base.modes
    ]
    assert [m.templates for m in cuda.modes] == [m.templates for m in base.modes]
    assert cuda.description != auk_cuda_capabilities().description


def test_the_base_estimate_is_slower_than_flash_and_records_the_cold_load():
    base, flash = auk_cuda_capabilities("base"), auk_cuda_capabilities()
    slow, quick = base.mode("clone").estimate, flash.mode("clone").estimate
    assert slow is not None and quick is not None and slow.rtf > quick.rtf
    assert base.load_seconds == 12.7
    assert "Runs on CUDA" in base.description


def test_design_keeps_its_own_slower_estimate():
    # Design runs a voice sample and then a clone call, so it charges a higher rate.
    base = auk_cuda_capabilities("base")
    design, clone = base.mode("design").estimate, base.mode("clone").estimate
    assert design is not None and clone is not None
    assert design.rtf == 6.5
    assert clone.rtf == 2.5


def test_the_loading_policy_names_the_same_release_the_child_pins():
    loading = auk_cuda_capabilities("base").loading
    assert (loading.policy, loading.repository, loading.revision) == (
        "download_on_prepare",
        VARIANTS["base"].repository,
        VARIANTS["base"].revision,
    )
    assert "18 GB" in loading.note
    assert (VARIANTS["base"].repository, VARIANTS["base"].revision) == (AUK_MODEL, AUK_REVISION)
    assert (ENCODER_MODEL, ENCODER_REVISION) == (ENCODER_REPO, CHILD_ENCODER_REVISION)


def test_storage_pins_the_release_and_its_encoder():
    assets = storage_assets(Mock())

    assert [(asset.label, asset.location, asset.source, asset.revision) for asset in assets] == [
        ("Weights", AUK_MODEL, "hub", AUK_REVISION),
        ("Weights", ENCODER_MODEL, "hub", ENCODER_REVISION),
    ]
    assert assets[0].required == ("config.yaml", "auk_base.safetensors", "vae.safetensors")


def test_base_takes_a_reference_to_64_5_seconds_and_a_clone_call_to_60():
    base, flash = auk_cuda_capabilities("base"), auk_cuda_capabilities()
    assert (base.max_reference_seconds, flash.max_reference_seconds) == (64.5, 120)
    assert "AuK Flash" in base.reference_limit_note and flash.reference_limit_note == ""
    lengths = {mode.id: next(p for p in mode.params if p.id == "seconds").maximum for mode in base.modes}
    assert lengths == {"clone": 60, "design": 120, "edit": 120}
    assert base.mode("clone").parse_options({"seconds": "60"})["seconds"] == 60
    with pytest.raises(InvalidJob, match="seconds must be between 0 and 60"):
        base.mode("clone").parse_options({"seconds": "60.5"})
