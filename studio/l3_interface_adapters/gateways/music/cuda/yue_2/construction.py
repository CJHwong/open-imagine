"""Composition factory for music/cuda/yue_2: one entry per measured build.

The picker is the backend list, so a build the studio can run is an entry. Both entries
start the same child with a different `--quantize`, and each one carries its own badge, its
own estimate and its own memory figure.
"""

import os
import shutil
from functools import partial
from pathlib import Path

from studio.l1_entities.model_asset import ModelAsset
from studio.l1_entities.model_configuration_error import ModelConfigurationError
from studio.l2_use_cases.boundaries.model_configuration_gateway import ModelConfigurationGateway
from studio.l2_use_cases.model_provider import ModelProvider
from studio.l3_interface_adapters.gateways.music.cuda.yue_2 import yue2_pack_spec
from studio.l3_interface_adapters.gateways.music.cuda.yue_2.memory_estimate import estimate_peak_gib
from studio.l3_interface_adapters.gateways.music.cuda.yue_2.storage_assets import storage_assets_for
from studio.l3_interface_adapters.gateways.music.cuda.yue_2.yue2_cuda_backend_gateway import Yue2CudaBackendGateway
from studio.l3_interface_adapters.gateways.preparation import engine_environment
from studio.l3_interface_adapters.gateways.stdio_child import StdioChild

DEFAULT_MODEL = "m-a-p/YuE2-3B"
DEFAULT_PACK_DIR = "~/.cache/open-imagine/yue2-nvfp4"
"""Where `quantize = "nvfp4"` keeps the packed weights it builds on first use."""

# build -> (post-transcription idle, pre-transcription idle) in GiB. The upper is the
# residence budget; the lower is the memory a resident credit and a reclaim can count.
# The fp8 build is not measured. Its budget takes the larger bf16 figure as an upper bound;
# it gets no credit, because the bf16 idle is not a lower bound for a smaller build. Measured
# on the DGX Spark, 2026-12-05.
FOOTPRINTS = {
    "bf16": (14.8, 11.8),
    "nvfp4": (10.3, 7.2),
    "fp8": (14.8, None),
}

# backend id -> (name in the picker, the build this entry runs, its resident memory in GiB).
# The transcriber holds 2.52 GiB after the first transcription and stays for the child's
# life. The post-transcription idle is 14.8 GiB on bf16 and 10.3 on nvfp4, retained
# allocator blocks included. Measured on the DGX Spark, 2026-12-05.
BUILDS = {
    "yue_2": ("YuE2", "bf16", FOOTPRINTS["bf16"][0]),
    "yue_2_nvfp4": ("YuE2 NVFP4", "nvfp4", FOOTPRINTS["nvfp4"][0]),
}

QUANTIZERS = {"bf16", "fp8", "nvfp4"}


def configured_quantize(config: ModelConfigurationGateway, backend_id: str, default: str) -> str:
    return str(config.backend(backend_id).get("quantize", default))


def _measured_model(config: ModelConfigurationGateway, backend_id: str) -> bool:
    """The figures below are for this checkpoint at its pinned revision. Another one has no
    measurement, and its idle size is not known."""
    return str(config.backend(backend_id).get("model", DEFAULT_MODEL)) == DEFAULT_MODEL


def footprint_for(backend_id: str, default: str):
    def footprint(config: ModelConfigurationGateway) -> float | None:
        if not _measured_model(config, backend_id):
            return None
        return FOOTPRINTS.get(configured_quantize(config, backend_id, default), FOOTPRINTS[default])[0]

    return footprint


def credit_for(backend_id: str, default: str):
    def credit(config: ModelConfigurationGateway) -> float | None:
        if not _measured_model(config, backend_id):
            return None
        return FOOTPRINTS.get(configured_quantize(config, backend_id, default), FOOTPRINTS[default])[1]

    return credit


def uv_launcher() -> str:
    """The uv that runs the studio, so the child's environment matches its version."""
    found = os.environ.get("UV") or shutil.which("uv")
    if not found:
        raise ModelConfigurationError("YuE2 on CUDA needs uv on PATH.")
    return found


def backend_factory(backend_id: str):
    """The factory for one entry. The entry names the build it runs, and the section keeps
    its own settings, so two entries can keep two packs."""
    name, default_quantize, _ = BUILDS[backend_id]

    def build(config: ModelConfigurationGateway, **_):
        settings = config.backend(backend_id)
        model = str(settings.get("model", DEFAULT_MODEL))
        quantize = configured_quantize(config, backend_id, default_quantize)
        if quantize not in QUANTIZERS:
            raise ModelConfigurationError(
                f"[{backend_id}].quantize is {quantize!r}; it must be one of {', '.join(sorted(QUANTIZERS))}."
            )
        script = Path(__file__).with_name("yue2_cuda_child.py")
        pack_dir = str(settings.get("pack_dir", DEFAULT_PACK_DIR))
        command = [
            uv_launcher(),
            "run",
            "--python",
            "3.12",
            "--script",
            str(script),
            "--model",
            model,
            "--quantize",
            quantize,
            "--pack-dir",
            str(Path(pack_dir).expanduser()),
        ]
        return Yue2CudaBackendGateway(
            StdioChild(command),
            backend_id=backend_id,
            name=name,
            badge=quantize,
            fetch_transcription=(*command, "--fetch-transcription"),
        )

    return build


def pack_assets_for(backend_id: str):
    """The pack an nvfp4 run reads, where the child writes it, with the manifest the child
    will check. bf16 and fp8 quantize in the engine and read no pack."""
    _, default_quantize, _ = BUILDS[backend_id]

    def assets(config: ModelConfigurationGateway) -> tuple[ModelAsset, ...]:
        settings = config.backend(backend_id)
        if configured_quantize(config, backend_id, default_quantize) != "nvfp4":
            return ()
        model = str(settings.get("model", DEFAULT_MODEL))

        def expected():
            return yue2_pack_spec.expected_manifest(model, yue2_pack_spec.source_revision(model))

        folder = Path(str(settings.get("pack_dir", DEFAULT_PACK_DIR))).expanduser() / model.replace("/", "--")
        return (ModelAsset("Pack", str(folder), "pack", expected=expected),)

    return assets


def memory_estimator(backend_id: str, default_quantize: str):
    def estimator(config):
        if not _measured_model(config, backend_id):
            return lambda payload: None
        quantize = configured_quantize(config, backend_id, default_quantize)
        return partial(estimate_peak_gib, quantize=quantize)

    return estimator


def environments(config: ModelConfigurationGateway):
    return (engine_environment(Path(__file__).with_name("yue2_cuda_child.py"), "3.12"),)


CUDA_KEYS = frozenset({"model", "quantize", "pack_dir"})
"""Each CUDA YuE2 build reads these from its own table."""

PROVIDER = ModelProvider(
    "yue_2",
    "music",
    backend_factory("yue_2"),
    settings=(("yue_2", CUDA_KEYS),),
    estimator=memory_estimator("yue_2", "bf16"),
    engine="cuda",
    storage_assets=storage_assets_for("yue_2"),
    ready_assets=pack_assets_for("yue_2"),
    storage_name="YuE2",
    resident_gib=BUILDS["yue_2"][2],
    resident_credit_gib=FOOTPRINTS["bf16"][1],
    resident_gib_for_config=footprint_for("yue_2", "bf16"),
    resident_credit_gib_for_config=credit_for("yue_2", "bf16"),
    environments=environments,
)

NVFP4_PROVIDER = ModelProvider(
    "yue_2_nvfp4",
    "music",
    backend_factory("yue_2_nvfp4"),
    settings=(("yue_2_nvfp4", CUDA_KEYS),),
    estimator=memory_estimator("yue_2_nvfp4", "nvfp4"),
    engine="cuda",
    # The same checkpoint as the bf16 entry, which every load still reads for the layers the
    # pack does not carry, plus the pack a prepare builds. On disk this build is the larger one.
    storage_assets=storage_assets_for("yue_2_nvfp4"),
    ready_assets=pack_assets_for("yue_2_nvfp4"),
    storage_name="YuE2 NVFP4",
    storage_roots=(os.path.expanduser(DEFAULT_PACK_DIR),),
    resident_gib=BUILDS["yue_2_nvfp4"][2],
    resident_credit_gib=FOOTPRINTS["nvfp4"][1],
    resident_gib_for_config=footprint_for("yue_2_nvfp4", "nvfp4"),
    resident_credit_gib_for_config=credit_for("yue_2_nvfp4", "nvfp4"),
    environments=environments,
)
