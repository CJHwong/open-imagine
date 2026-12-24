"""Pinned source identity and paths; no model engine is imported here."""

import json
from pathlib import Path

ENGINE_COMMIT = "63893b3f33a62316a8b2065bcfba69ec0cc49aff"
DEFAULT_ENGINE = "~/Library/Caches/open-imagine/engines/minimax-h3-63893b3"
DEFAULT_MODELS = "~/Library/Caches/models/minimax-h3"
MAX_RESULT_BYTES = 128 * 1024 * 1024
BASE_PACK = "h3-dit-q8"
# The converted HyperFlow H3 Flash transformer. It shares every other file with the base model.
FLASH_PACK = "h3-flash-dit-q8"
# The Flash transformer for a clip with pictures. HyperFlow distilled `ref2va` on its own, so a
# picture needs these weights: the pack above reads a picture, but it does not hold the subject.
FLASH_PICTURE_PACK = "h3-flash-ref-dit-q8"
FLASH_PACKS = (FLASH_PACK, FLASH_PICTURE_PACK)
# The Ref2VA transformer for a clip or a sound as a reference, and for an edit's source clip:
# MiniMax's own `Ref2VA/transformer`, pruned and quantized to 8 bits by blackestk. A second
# download, so a folder without it keeps every other kind of clip.
REFERENCE_PACK = "h3-ref-dit-q8"
# The pinned release that FLASH_PICTURE_PACK converts from: its `ref2va_int8_convrot` folder,
# about 16 GB, under the MiniMax H3 Community License. A prepare converts FLASH_PACK from the
# `fl2va_int8_convrot` folder. It leaves the picture pack out, so a refusal names its recipe.
FLASH_SOURCE = ("VideoRebirthAI/hyperflow-h3-flash", "61f1311bb1c8fac290d1c5121f4ebbb44525f446")
PACK_SETUP = {
    REFERENCE_PACK: (
        "Fetch it, about 21 GB, with "
        "`uv run python -m studio.l3_interface_adapters.gateways.video.mlx.minimax_h3.download --reference`."
    ),
    FLASH_PICTURE_PACK: (
        f"Download `ref2va_int8_convrot` from {FLASH_SOURCE[0]} at {FLASH_SOURCE[1][:8]} and convert it, "
        'as "Install the Flash picture pack" in the H3 setup guide says.'
    ),
}


def shared_files(root: Path) -> tuple[Path, ...]:
    """What every transformer reads beside itself."""
    return (
        root / "ddalcu-q8" / "text_encoder.safetensors",
        root / "ddalcu-q8" / "video_vae.safetensors",
        root / "ddalcu-q8" / "audio_vae.safetensors",
        root / "ddalcu-q8" / "tokenizer.json",
        root / "ddalcu-q8" / "tokenizer_config.json",
        root / "ddalcu-q8" / "config.json",
        root / "upstream-meta" / "FL2VA" / "text_encoder" / "config.json",
    )


def pack_files(root: Path, pack: str) -> tuple[Path, ...]:
    names = ("model.safetensors.index.json", "config.json", "quant_config.json")
    return tuple(root / pack / name for name in (*names, *(("flash.json",) if pack in FLASH_PACKS else ())))


def model_files(root: Path, pack: str = BASE_PACK) -> tuple[Path, ...]:
    return (*pack_files(root, pack), *shared_files(root))


def _all_there(files: tuple[Path, ...]) -> bool:
    return all(path.is_file() and path.stat().st_size for path in files)


def shared_ready(root: Path) -> bool:
    try:
        return _all_there(shared_files(root))
    except OSError:
        return False


def weights_ready(root: Path, pack: str = BASE_PACK) -> bool:
    try:
        if not _all_there(model_files(root, pack)):
            return False
        folder = root / pack
        quant = json.loads((folder / "quant_config.json").read_text())
        index = json.loads((folder / "model.safetensors.index.json").read_text())
        if not isinstance(quant, dict) or quant.get("bits") != 8 or quant.get("group_size") != 64:
            return False
        shards = index.get("weight_map") if isinstance(index, dict) else None
        if not isinstance(shards, dict) or not shards:
            return False
        if pack in FLASH_PACKS:
            flash = json.loads((folder / "flash.json").read_text())
            if not isinstance(flash, dict) or not {"hyperflow_gate", "dropped_blocks"} <= flash.keys():
                return False
        return all(
            isinstance(name, str)
            and Path(name).name == name
            and (folder / name).is_file()
            and (folder / name).stat().st_size > 0
            for name in shards.values()
        )
    except (OSError, ValueError):
        return False


def missing_pack(root: Path, pack: str) -> str | None:
    """The refusal for a job that needs `pack` while its folder is incomplete, or None when it is ready.

    The picture and reference packs are separate downloads, so the refusal names the folder and its recipe."""
    if weights_ready(root, pack):
        return None
    return f"The {pack} folder in the H3 model folder is incomplete. {PACK_SETUP[pack]}"
