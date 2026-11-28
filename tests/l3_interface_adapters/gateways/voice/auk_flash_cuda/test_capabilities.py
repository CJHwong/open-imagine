"""AuK Flash on CUDA keeps the Flash identity on this host's weights and estimate."""

from unittest.mock import Mock

from studio.l3_interface_adapters.gateways.voice.auk_flash_cuda.storage_assets import (
    ENCODER_MODEL,
    FLASH_MODEL,
    storage_assets,
)
from studio.l3_interface_adapters.gateways.voice.auk_runtime.capabilities import auk_capabilities, auk_cuda_capabilities


def test_the_cuda_backend_keeps_the_flash_modes_but_takes_its_own_identity():
    cuda, flash = auk_cuda_capabilities(), auk_capabilities("flash")
    assert (cuda.backend_id, cuda.name, cuda.badge) == ("auk_flash_cuda", "AuK Flash", "bf16")
    assert [(m.id, m.min_references, m.max_references) for m in cuda.modes] == [
        (m.id, m.min_references, m.max_references) for m in flash.modes
    ]
    assert [m.templates for m in cuda.modes] == [m.templates for m in flash.modes]


def test_the_cuda_estimate_is_faster_than_the_mlx_one_and_records_the_cold_load():
    cuda, flash = auk_cuda_capabilities(), auk_capabilities("flash")
    quick, slow = cuda.mode("clone").estimate, flash.mode("clone").estimate
    assert quick is not None and slow is not None and quick.rtf < slow.rtf
    assert cuda.load_seconds == 9.8
    assert "Runs on CUDA" in cuda.description


def test_the_loading_policy_names_the_same_release_the_child_pins():
    from studio.l3_interface_adapters.gateways.voice.auk_flash_cuda.auk_flash_cuda_child import (
        ENCODER_REPO,
        FLASH_REPO,
        FLASH_REVISION,
    )

    loading = auk_cuda_capabilities().loading
    assert (loading.policy, loading.repository, loading.revision) == (
        "download_on_prepare",
        FLASH_REPO,
        FLASH_REVISION,
    )
    assert "18 GB" in loading.note
    assert (FLASH_MODEL, ENCODER_MODEL) == (FLASH_REPO, ENCODER_REPO)


def test_storage_names_the_release_and_its_encoder():
    assets = storage_assets(Mock())

    assert [(asset.label, asset.location, asset.source) for asset in assets] == [
        ("Weights", FLASH_MODEL, "hub"),
        ("Weights", ENCODER_MODEL, "hub"),
    ]
