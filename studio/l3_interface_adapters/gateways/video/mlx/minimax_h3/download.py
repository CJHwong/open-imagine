"""Download the three pinned weight sources, and the Ref2VA pack on request, without loading a model.

The DiT is the pre-quantized MLX pack, so no local quantization step follows the download.
"""

import argparse
from pathlib import Path

from .runtime import DEFAULT_MODELS, REFERENCE_PACK

BASE_SOURCE = (
    "pipenetwork/MiniMax-H3-MLX-8bit",
    "e55f97c8ebf340066de8d6b4554a2a6767fe54e9",
    "h3-dit-q8",
    (
        "model-00001-of-00007.safetensors",
        "model-00002-of-00007.safetensors",
        "model-00003-of-00007.safetensors",
        "model-00004-of-00007.safetensors",
        "model-00005-of-00007.safetensors",
        "model-00006-of-00007.safetensors",
        "model-00007-of-00007.safetensors",
        "model.safetensors.index.json",
        "config.json",
        "quant_config.json",
        "LICENSE",
        "README.md",
    ),
)
# The text encoder, the VAEs and the tokenizer, which H3 and H3 Flash both read.
SHARED_SOURCES = (
    (
        "ddalcu/MiniMax-H3-FL2VA-MLX-Serve-8bit",
        "64314cde0ac6d90f132bc94ae58e0c82f77396c6",
        "ddalcu-q8",
        (
            "text_encoder.safetensors",
            "video_vae.safetensors",
            "audio_vae.safetensors",
            "config.json",
            "tokenizer.json",
            "tokenizer_config.json",
            "vocab.json",
            "merges.txt",
            "LICENSE",
            "NOTICE",
            "MODIFICATIONS.md",
        ),
    ),
    (
        "MiniMaxAI/MiniMax-H3",
        "42ed227ee7df40d41602854ae760620d6eb651fe",
        "upstream-meta",
        ("FL2VA/text_encoder/config.json", "FL2VA/model_index.json", "LICENSE"),
    ),
)
SOURCES = (BASE_SOURCE, *SHARED_SOURCES)

# The Ref2VA pack, 21 GB, fetched only with `--reference`: a clip or a sound as a reference and an
# edit need it, and nothing else does. MiniMax H3 Community License, as the rest of the weights.
REFERENCE_SOURCE = (
    "blackestk/MiniMax-H3-Ref2VA-MLX-pruned-Q8",
    "01ae4a8369511dfe0c26f631ee9d6b67b83e2945",
    REFERENCE_PACK,
    (
        "model-00001.safetensors",
        "model-00002.safetensors",
        "model-00003.safetensors",
        "model-00004.safetensors",
        "model-00005.safetensors",
        "model.safetensors.index.json",
        "config.json",
        "quant_config.json",
        "LICENSE",
        "NOTICE",
        "README.md",
    ),
)


def download(root, fetch, reference=False):
    for repo, revision, folder, files in (*SOURCES, *((REFERENCE_SOURCE,) if reference else ())):
        for filename in files:
            fetch(repo, filename=filename, revision=revision, local_dir=root / folder)


def main():
    from huggingface_hub import hf_hub_download

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=Path(DEFAULT_MODELS).expanduser())
    parser.add_argument("--reference", action="store_true", help="also fetch the Ref2VA pack, 21 GB")
    args = parser.parse_args()
    download(args.model_dir, hf_hub_download, args.reference)


if __name__ == "__main__":
    main()
