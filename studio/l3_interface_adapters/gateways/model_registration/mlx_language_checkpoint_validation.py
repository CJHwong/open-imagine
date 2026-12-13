"""Validate one public model-registration format."""

from studio.l1_entities.language_capabilities import LanguageCapabilities
from studio.plugins import API_VERSION
from studio.plugins.mlx_language_checkpoint_registration import MlxLanguageCheckpointRegistration

# The sampler settings a plugin may set. The studio owns max_tokens and the streaming flags.
SAMPLING_KEYS = frozenset({"temperature", "top_p", "top_k", "min_p", "repetition_penalty"})


def validate(checkpoint: MlxLanguageCheckpointRegistration, kind: str, name: str) -> None:
    if kind != "language":
        raise ValueError(
            "an MlxLanguageCheckpointRegistration is a language model: register it under open_imagine.models.language"
        )
    if checkpoint.api_version != API_VERSION:
        raise ValueError(f"expected MlxLanguageCheckpointRegistration API version {API_VERSION}")
    if checkpoint.backend_id != name:
        raise ValueError(f"expected an MlxLanguageCheckpointRegistration with backend_id {name!r}")
    for field in ("name", "repo", "description"):
        if not isinstance(getattr(checkpoint, field), str):
            raise ValueError(f"an MlxLanguageCheckpointRegistration's {field} must be text")
    if not checkpoint.repo.strip():
        raise ValueError("an MlxLanguageCheckpointRegistration needs a repo")
    if not isinstance(checkpoint.images, bool):
        raise ValueError("an MlxLanguageCheckpointRegistration's images must be True or False")
    if not isinstance(checkpoint.sampling, tuple) or not all(
        isinstance(pair, tuple) and len(pair) == 2 and isinstance(pair[0], str) for pair in checkpoint.sampling
    ):
        raise ValueError("an MlxLanguageCheckpointRegistration's sampling must be (name, value) pairs")
    unknown = sorted({key for key, _ in checkpoint.sampling} - SAMPLING_KEYS)
    if unknown:
        raise ValueError(
            f"an MlxLanguageCheckpointRegistration cannot set {', '.join(unknown)}: "
            f"its sampling takes only {', '.join(sorted(SAMPLING_KEYS))}"
        )
    # The record builds a capability record, which checks the counts and the ids.
    capabilities(checkpoint)


def capabilities(checkpoint: MlxLanguageCheckpointRegistration) -> LanguageCapabilities:
    return LanguageCapabilities(
        backend_id=checkpoint.backend_id,
        name=checkpoint.name,
        description=checkpoint.description,
        inputs=("text", "image") if checkpoint.images else ("text",),
        max_images=checkpoint.max_images,
        context_tokens=checkpoint.context_tokens,
        max_output_tokens=checkpoint.max_output_tokens,
        resident_gib=checkpoint.resident_gib,
    )
