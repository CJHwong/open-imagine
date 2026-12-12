"""Calibrated estimator fixtures and composition helpers; no model runs."""

import atexit
import base64
import io
import json
import os
import shutil
import tempfile
from functools import cache
from pathlib import Path

import pytest
from PIL import Image

from studio.l3_interface_adapters.api.resource_admission import ResourceAdmission
from studio.l3_interface_adapters.gateways.in_memory.studio_settings_gateway import InMemoryStudioSettingsGateway
from studio.l3_interface_adapters.gateways.memory import catalog_memory_estimate_gateway as memory_catalog
from studio.l3_interface_adapters.gateways.model_catalog.registry import build_memory_estimates
from studio.l3_interface_adapters.gateways.video.mlx.ltx_2_5.storage_assets import PACK
from studio.l4_frameworks_and_drivers.config import Config


def _qwen_settings(qwen_turbo_quantize):
    return {} if qwen_turbo_quantize is None else {"quantize": qwen_turbo_quantize}


def recorded_ltx25_pack(folder, revision=PACK.revision, names=PACK.required):
    """A folder as the hub writes it: each file, and a record of its revision written after it."""
    records = Path(folder) / ".cache" / "huggingface" / "download"
    records.mkdir(parents=True, exist_ok=True)
    for name in names:
        (Path(folder) / name).write_bytes(b"weights")
        stamp = os.stat(Path(folder) / name).st_mtime + 1
        (records / f"{name}.metadata").write_text(f"{revision}\netag\n{stamp}\n")
    return Path(folder)


@cache
def _shared_ltx25_pack():
    folder = tempfile.mkdtemp(prefix="ltx25-pack-")
    atexit.register(shutil.rmtree, folder, True)
    return str(recorded_ltx25_pack(folder))


def _lora(name):
    """A LoRA table entry whose file is no larger than the one the LTX-2.5 figures measured."""
    path = Path(_shared_ltx25_pack()) / f"{name}.safetensors"
    path.write_bytes(b"lora")
    return {"id": name, "label": name, "path": str(path)}


def _calibrated_config(qwen_turbo_quantize):
    """The measured setups: the Qwen build asked for, and the pinned LTX-2.5 pack in its folder."""
    return Config(
        "",
        (),
        "",
        (),
        {
            "qwen_image_2_1_turbo": _qwen_settings(qwen_turbo_quantize),
            "mlx_video": {"model_ltx25": _shared_ltx25_pack()},
            "ltx_2_5": {"loras": [_lora(name) for name in ("big", "lora")]},
        },
    )


def estimate_peak_gib(payload, total_memory_gib, *, qwen_turbo_quantize=None):
    return build_memory_estimates(_calibrated_config(qwen_turbo_quantize)).estimate(payload, total_memory_gib)


def admission_for(headroom, qwen_turbo_quantize=None, resident_gib=None, *, enabled=True):
    return ResourceAdmission(
        headroom,
        build_memory_estimates(_calibrated_config(qwen_turbo_quantize)),
        InMemoryStudioSettingsGateway(enabled),
        resident_gib,
    )


@pytest.fixture(autouse=True)
def calibrated_mac_estimate_platform(monkeypatch):
    monkeypatch.setattr(memory_catalog.sys, "platform", "darwin")
    monkeypatch.setattr(memory_catalog, "_machine_name", lambda: "Apple M5 Pro")


def encoded_png(width, height):
    image = Image.new("RGB", (width, height), (90, 120, 150))
    encoded = io.BytesIO()
    image.save(encoded, format="PNG")
    return base64.b64encode(encoded.getvalue()).decode("ascii")


def estimate(kind, backend, mode="generate", **options):
    return estimate_peak_gib({"kind": kind, "backend": backend, "mode": mode, **options}, 64)


def json_list_reference(encoded):
    return json.dumps([{"png_base64": encoded}])
