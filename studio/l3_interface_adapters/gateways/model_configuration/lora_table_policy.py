"""A provider's policy for Studio LoRA tables, independent of weight-file formats.

A model can use this common schema, narrow its options, or implement a different
configuration reader in its own package. Weight decoding stays with its runtime.
"""

from dataclasses import dataclass

OPTION_FIELDS = frozenset(
    {
        "strength",
        "min_strength",
        "max_strength",
        "strength_step",
        "recommended",
        "trigger",
        "hint",
    }
)


VIDEO_OPTION_FIELDS = OPTION_FIELDS | {"credit", "keyframes", "pictures", "transformer"}
"""A video model also takes a credit line, which the page shows beside the clip, the keyframes a
LoRA adds and whether it keeps plain pictures, and the transformer its gateway loads for it."""


@dataclass(frozen=True)
class LoraTablePolicy:
    mode_scoped: bool
    supported_options: frozenset[str] = OPTION_FIELDS
