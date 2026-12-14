"""The request and the answer of the Prompt Assistant's two operations.

Enhance writes a better prompt from a loose request. Refine changes an existing prompt as an
instruction says, and keeps every part the instruction does not name. Both run the same
inference; the operation decides the rules the model reads.
"""

from dataclasses import dataclass

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.image_job import ReferenceImage

# A reference of one of these kinds reaches the language model as an image. A keyframe is a
# picture that sits on a frame, so an attached image may name one.
IMAGE_REFERENCE_KINDS = frozenset({"picture", "keyframe", "image"})


@dataclass(frozen=True)
class PromptReference:
    """One reference of the run the prompt is for, with the label the prompt must use.

    The label comes from the generation plan, so the assistant writes the same name the
    run will read: `<Picture 2>` on MiniMax H3 MLX where a keyframe holds `<Picture 1>`,
    or `<Audio 1>`/`<Video 1>` for a source clip that carries sound.
    """

    kind: str
    label: str


def check_reference_mapping(
    references: tuple[PromptReference, ...],
    image_labels: tuple[str, ...],
    image_count: int,
) -> tuple[str, ...]:
    """The label of each attached image, or a refusal of an explicit mapping it cannot use.

    With no `image_labels`, the old contract stays: the caller sends its images in the plan's
    picture order, and the writer numbers pictures from 1 when the plan names none. An
    explicit `image_labels` list names the reference of each image, so a reordered or partly
    attached picture never pairs by position. An inconsistent explicit mapping is refused,
    never replaced by the old order.
    """
    seen: set[str] = set()
    for reference in references:
        if reference.label in seen:
            raise InvalidJob(f"reference_labels repeats {reference.label}.")
        seen.add(reference.label)
    if not image_labels:
        # The old contract. It still refuses an image that the plan gives no picture label,
        # because the writer would receive a picture with no name.
        if image_count and references:
            pictures = sum(1 for reference in references if reference.kind == "picture")
            if image_count > pictures:
                raise InvalidJob(
                    f"reference_labels names {pictures} picture(s); the request carries {image_count} images"
                )
        return ()
    if not references:
        raise InvalidJob("image_labels needs reference_labels: send the plan's labels first.")
    if any(not isinstance(label, str) or not label.strip() for label in image_labels):
        raise InvalidJob("each image_labels entry must be a non-empty label.")
    if len(image_labels) != image_count:
        raise InvalidJob(
            f"image_labels names {len(image_labels)} label(s); the request carries {image_count} image(s)."
        )
    kinds = {reference.label: reference.kind for reference in references}
    for label in image_labels:
        if label not in kinds:
            raise InvalidJob(f"image_labels names {label}, which reference_labels does not name.")
        if kinds[label] not in IMAGE_REFERENCE_KINDS:
            raise InvalidJob(f"image_labels names {label}, a {kinds[label]} reference, not a picture.")
    if len(set(image_labels)) != len(image_labels):
        repeated = next(label for label in image_labels if image_labels.count(label) > 1)
        raise InvalidJob(f"image_labels repeats {repeated}.")
    return image_labels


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
    image_labels: tuple[str, ...] = ()
    """The plan's label for each attached image, in the order of `images`. Empty: the old
    contract, where images follow the plan's picture order or start at 1 with no plan."""
    generation_mode: str = ""
    """The generation workflow the prompt is for, such as `edit` or `extend`. Empty: the
    request names none, and the writer sees the profile's writing grammar only."""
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
class PromptSectionDiff:
    """One named section, before and after a Refine, taken from the merged result."""

    name: str
    before: str
    after: str


@dataclass(frozen=True)
class LanguageAttempt:
    """The cost of one inference of an operation, selected or not.

    A refused or missing answer adds no attempt: there is no reply to measure. A retry that
    ran and wrote text adds one, even when the studio keeps the earlier answer.
    """

    index: int
    selected: bool
    prompt_tokens: int
    cached_prompt_tokens: int
    generated_tokens: int
    load_seconds: float
    prefill_seconds: float
    generate_seconds: float
    peak_memory_gib: float | None
    truncated: bool = False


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
    changed_sections: tuple[str, ...] = ()
    """Refine of a sectioned prompt: the names of the sections the merged result changed."""
    diff: tuple[PromptSectionDiff, ...] = ()
    """Refine of a sectioned prompt: each changed section, before and after the merge."""
    attempts: tuple[LanguageAttempt, ...] = ()
    """Every inference that returned text, in order, with the selected one marked."""
    selected_attempt: int = 0
    """The index in `attempts` of the reply that the returned prompt came from."""
    max_peak_memory_gib: float | None = None
    """The largest peak memory over every attempt, selected or not."""
