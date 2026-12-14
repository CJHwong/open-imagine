"""The request and the answer of the Prompt Assistant's two operations.

Enhance writes a better prompt from a loose request. Refine changes an existing prompt as an
instruction says, and keeps every part the instruction does not name. Both run the same
inference; the operation decides the rules the model reads.
"""

from dataclasses import dataclass

from studio.l1_entities.image_job import ReferenceImage


@dataclass(frozen=True)
class PromptReference:
    """One reference of the run the prompt is for, with the label the prompt must use.

    The label comes from the generation plan, so the assistant writes the same name the
    run will read: `<Picture 2>` on MiniMax H3 MLX where a keyframe holds `<Picture 1>`,
    or `<Audio 1>`/`<Video 1>` for a source clip that carries sound.
    """

    kind: str
    label: str


@dataclass(frozen=True)
class PromptAssistRequest:
    operation: str
    prompt: str
    """Enhance: the user's request. Refine: the existing prompt."""
    target_model: str
    instruction: str = ""
    """Refine only: what to change."""
    target_mode: str = ""
    """The target model's input mode. Empty: the profile picks one from the pictures."""
    images: tuple[ReferenceImage, ...] = ()
    references: tuple[PromptReference, ...] = ()
    """The run's references, with the plan's labels. Empty: the assistant numbers pictures
    from 1, as it did before plans named them."""
    language_model: str = ""
    """The inference model. Empty: the selected one."""
    duration_seconds: float | None = None
    """The length of the clip the prompt is for, when the target model needs one."""
    custom_instructions: str = ""
    """The caller's own rules for each prompt. They add to the rules of the operation."""
    profile: str = ""


@dataclass(frozen=True)
class LanguageReply:
    """What one inference returns, with the counts that a latency report needs."""

    text: str
    prompt_tokens: int
    generated_tokens: int
    prefill_seconds: float
    generate_seconds: float
    cached_prompt_tokens: int = 0
    """Prompt tokens that a kept prefix cache served, so the model did not read them again."""
    peak_memory_gib: float | None = None
    load_seconds: float = 0.0
    """The load this call made, 0 when the model was resident. The load and the inference run
    in one call on the GPU thread, so no release of another request falls between them."""
    truncated: bool = False
    """True when the answer stopped at the token budget rather than at its end."""


@dataclass(frozen=True)
class PromptAssistTimings:
    load_seconds: float
    """0 on a warm start: the model was already resident."""
    prefill_seconds: float
    generate_seconds: float
    total_seconds: float
    """From the lock to the answer, guide and load included."""


@dataclass(frozen=True)
class PromptAssistResult:
    prompt: str
    operation: str
    language_model: str
    profile: str
    target_model: str
    target_mode: str
    cold_start: bool
    timings: PromptAssistTimings
    prompt_tokens: int
    cached_prompt_tokens: int
    generated_tokens: int
    images: int
    peak_memory_gib: float | None = None
    note: str = ""
    """Refine only: one sentence from the model that tells what it changed. Empty when the
    model wrote none. The model can be wrong; the difference of the two prompts is the fact."""
    warning: str = ""
    """A reason to read the prompt before using it, such as a quoted line the model moved
    out of its dialogue tag. The prompt is still returned: the warning names the line."""
