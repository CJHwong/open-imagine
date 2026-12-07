import os
import sys

import pytest

from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.construction import memory_ceiling, memory_estimator
from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.storage_assets import PACK
from tests.support.memory_estimates import recorded_ltx25_pack as fill

RECORDS = os.path.join(".cache", "huggingface", "download")


class Config:
    def __init__(self, model):
        self._model = model

    def backend(self, name):
        return {"model_ltx25": self._model} if name == "mlx_video" else {}


CLIP = {"kind": "video", "backend": "ltx_2_5", "mode": "generate", "width": 768, "height": 448, "num_frames": 121}
HUGE = {**CLIP, "width": 1920, "height": 1088, "num_frames": 361}


def test_the_pinned_pack_in_its_folder_gets_the_figure_and_the_ceiling(tmp_path):
    config = Config(str(fill(tmp_path)))

    assert memory_estimator(config)(CLIP) == pytest.approx(25.8, abs=0.05)
    assert memory_ceiling(config)(HUGE) == pytest.approx(66.5, abs=0.05)


@pytest.mark.parametrize(
    "model",
    ("", PACK.repository, "acme/ltx-2.5-finetune", "dgrauet/ltx-2.5-mlx-q4"),
)
def test_a_hub_id_or_no_model_reads_as_uncalibrated(model):
    """Even the pinned pack's own id: the prepare fetches a hub id at its latest commit."""
    config = Config(model)

    assert memory_estimator(config)(CLIP) is None
    assert memory_ceiling(config)(HUGE) is None


def test_a_folder_without_the_hub_records_reads_as_uncalibrated(tmp_path):
    for name in PACK.required:
        (tmp_path / name).write_bytes(b"weights")

    assert memory_estimator(Config(str(tmp_path)))(CLIP) is None
    assert memory_ceiling(Config(str(tmp_path)))(HUGE) is None


def test_a_folder_recorded_at_another_revision_reads_as_uncalibrated(tmp_path):
    config = Config(str(fill(tmp_path, revision="0" * 40)))

    assert memory_estimator(config)(CLIP) is None
    assert memory_ceiling(config)(HUGE) is None


def test_a_file_replaced_after_its_record_reads_as_uncalibrated(tmp_path):
    """A finetune copied over the pinned transformer keeps the old record, but the hub reads a
    record older than its file as stale, and so does the identity."""
    fill(tmp_path)
    replaced = tmp_path / "transformer-distilled.safetensors"
    later = os.stat(replaced).st_mtime + 10
    os.utime(replaced, (later, later))

    assert memory_estimator(Config(str(tmp_path)))(CLIP) is None
    assert memory_ceiling(Config(str(tmp_path)))(HUGE) is None


def test_a_missing_required_file_reads_as_uncalibrated(tmp_path):
    fill(tmp_path, names=PACK.required[1:])

    assert memory_ceiling(Config(str(tmp_path)))(HUGE) is None


def test_the_optional_audio_transformer_counts_only_when_present(tmp_path):
    fill(tmp_path)
    assert memory_ceiling(Config(str(tmp_path)))(HUGE) is not None

    (tmp_path / "transformer-dev.safetensors").write_bytes(b"someone else's weights")

    assert memory_ceiling(Config(str(tmp_path)))(HUGE) is None
    fill(tmp_path, names=("transformer-dev.safetensors",))
    assert memory_ceiling(Config(str(tmp_path)))(HUGE) is not None


def test_a_folder_named_with_a_tilde_is_expanded(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "pack").mkdir()
    fill(tmp_path / "pack")

    assert memory_ceiling(Config("~/pack"))(HUGE) is not None


@pytest.mark.parametrize("record", (f"{PACK.revision}\n", f"{PACK.revision}\netag\nlater\n", ""))
def test_a_short_or_unreadable_record_reads_as_uncalibrated(tmp_path, record):
    fill(tmp_path)
    (tmp_path / RECORDS / "transformer-distilled.safetensors.metadata").write_text(record)

    assert memory_ceiling(Config(str(tmp_path)))(HUGE) is None


def test_one_probe_serves_the_never_fits_check(tmp_path):
    from studio.l3_interface_adapters.api.resource_admission import GIB, ResourceAdmission
    from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway
    from studio.l3_interface_adapters.gateways.memory.catalog_memory_estimate_gateway import (
        CatalogMemoryEstimateGateway,
    )

    probes = []

    def headroom():
        probes.append(1)
        return 64 * GIB, 64 * GIB

    catalog = CatalogMemoryEstimateGateway(
        {}, ceilings={("video", "ltx_2_5"): memory_ceiling(Config(str(fill(tmp_path))))}, platform=sys.platform
    )
    ResourceAdmission(headroom, catalog, InMemoryStudioSettingsGateway(False)).refuse_never_fits(CLIP)

    assert probes == [1]
