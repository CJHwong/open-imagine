"""Registration for a language model executed by Studio's existing mlx-vlm runtime."""

from dataclasses import dataclass

from studio.plugins.api_version import MODEL_PLUGIN_API_VERSION


@dataclass(frozen=True)
class MlxLanguageCheckpointRegistration:
    """An entry point under `open_imagine.models.language` exports this record to run a
    language model on the studio's own mlx-vlm runtime. It brings no engine and no code: a
    Hugging Face repo or a local folder that mlx-vlm 0.7.3 loads, and what the model reads.

    `repo` is the default weights; the plugin's section can name others in `repo`, and a
    smaller answer budget in `max_tokens`. Set `images=True` only for a model with its own
    vision tower; the host refuses to load a model that declares images and has none.
    `sampling` holds mlx-vlm's sampler arguments: temperature, top_p, top_k.
    """

    backend_id: str
    name: str
    repo: str
    description: str = ""
    images: bool = False
    max_images: int = 0
    context_tokens: int = 32_768
    max_output_tokens: int = 1_024
    resident_gib: float | None = None
    sampling: tuple[tuple[str, float], ...] = (("temperature", 0.7), ("top_p", 0.9))
    api_version: int = MODEL_PLUGIN_API_VERSION
