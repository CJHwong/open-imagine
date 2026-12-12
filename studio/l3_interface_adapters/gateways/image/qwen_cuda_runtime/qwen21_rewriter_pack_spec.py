"""What an fp8 prompt card pack must match, readable without torch.

The rewriter child imports this beside itself and the studio imports it as a package module,
so both read one declaration. The studio compares a pack's `pack.json` with it when the model
is picked, and the child compares it again before it loads the pack.
"""

import hashlib
from pathlib import Path

PACK_FORMAT = 1

# How each linear layer of the language model and the output head is stored: torchao's fp8
# weights with one scale per row, multiplied against fp8 activations scaled per row, through
# torch's own kernels. The vision tower stays bf16.
FLOAT8 = {"dtype": "float8_e4m3fn", "granularity": "PerRow", "kernel_preference": "TORCH", "output_head": True}

# package -> the version the child's header installs. torch is not pinned in the header:
# torchvision==0.29.2 pins it, and its Linux wheel reports a build suffix, such as
# 2.15.0+cu132, that names the CUDA build and not the arithmetic. The child compares the
# release part. A pack written by other versions is not loaded.
RUNTIME_VERSIONS = {"torch": "2.15.0", "torchao": "0.18.0", "transformers": "5.24.1"}


def expected_manifest(model: str, source: str) -> dict:
    """Every field of `pack.json` that must match before the pack is trusted."""
    return {
        "format": PACK_FORMAT,
        "model": model,
        "source": source,
        "versions": dict(RUNTIME_VERSIONS),
        "float8": dict(FLOAT8),
    }


def pack_folder(root: str | Path, model: str) -> Path:
    """The folder of one card's pack under the configured pack directory."""
    return Path(root).expanduser() / model.replace("/", "--")


def source_revision(model: str) -> str:
    """The committed snapshot this card resolves to, when this machine can name one.

    The child loads the snapshot `refs/main` names, so that commit is the source. A local
    folder is named by each file's path, size and modification time: a rewrite changes the
    identity even at the same length, and hashing every shard on every start costs minutes.
    """
    try:
        from huggingface_hub.constants import HF_HUB_CACHE
    except ImportError:  # the unit tests run without the engine's packages
        HF_HUB_CACHE = ""
    if HF_HUB_CACHE:
        root = Path(HF_HUB_CACHE) / f"models--{model.replace('/', '--')}"
        reference = root / "refs" / "main"
        if reference.is_file():
            commit = reference.read_text().strip()
            if (root / "snapshots" / commit).is_dir():
                return commit
    local = Path(model).expanduser()
    if local.is_dir():
        digest = hashlib.sha256()
        for path in sorted(local.rglob("*")):
            if path.is_file():
                stat = path.stat()
                digest.update(f"{path.relative_to(local)}:{stat.st_size}:{stat.st_mtime_ns}".encode())
        return "local:" + digest.hexdigest()[:16]
    return "unknown"


def version_mismatch(found: dict) -> str | None:
    """Why the imported packages are not the declared ones, or None when they are."""
    wrong = [
        f"{name} is {found.get(name)}, the header installs {wanted}"
        for name, wanted in RUNTIME_VERSIONS.items()
        if str(found.get(name, "")).split("+")[0] != wanted
    ]
    return "; ".join(wrong) or None
