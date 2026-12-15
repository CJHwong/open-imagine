"""The Prompt Assistant's JSON contract: Enhance, Refine, and the language model choice."""

import binascii
import io
from collections.abc import Callable, Mapping
from dataclasses import asdict
from typing import Any

from PIL import Image, UnidentifiedImageError

from studio.l1_entities.errors import InvalidJob, UnreadableImage
from studio.l1_entities.image_job import ReferenceImage
from studio.l1_entities.language_capabilities import ENHANCE, REFINE
from studio.l1_entities.prompt_assistance import (
    PromptAssistRequest,
    PromptAssistResult,
    PromptReference,
    check_reference_mapping,
)
from studio.l2_use_cases.assist_prompt_use_case import AssistPromptUseCase
from studio.l2_use_cases.prompt_assistant_instructions import GENERATION_TASKS
from studio.l2_use_cases.select_language_model_use_case import (
    PromptAssistantDescription,
    SelectLanguageModelUseCase,
)
from studio.l3_interface_adapters.controllers.image_import_controller import ImageImportController, decode_image_base64

ENHANCE_FIELDS = frozenset(
    {
        "prompt",
        "profile",
        "target_model",
        "target_mode",
        "images",
        "model",
        "duration_seconds",
        "reference_labels",
        "image_labels",
        "generation_mode",
        "custom_instructions",
    }
)
REFINE_FIELDS = ENHANCE_FIELDS | {"instruction"}
MAX_IMAGES = 16
MAX_REFERENCES = 64


class PromptAssistantController:
    def __init__(self, assist: AssistPromptUseCase, models: SelectLanguageModelUseCase):
        self._assist = assist
        self._models = models

    def enhance(self, payload: Mapping[str, Any], should_stop: Callable[[], bool] = lambda: False) -> dict[str, Any]:
        return self._run(ENHANCE, payload, ENHANCE_FIELDS, should_stop)

    def refine(self, payload: Mapping[str, Any], should_stop: Callable[[], bool] = lambda: False) -> dict[str, Any]:
        return self._run(REFINE, payload, REFINE_FIELDS, should_stop)

    def describe(self) -> dict[str, Any]:
        return _description(self._models.describe())

    def select(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        unknown = sorted(set(payload) - {"model"})
        if unknown:
            raise InvalidJob(f"Unknown field(s) for model selection: {', '.join(unknown)}")
        model = payload.get("model")
        if not isinstance(model, str) or not model:
            raise InvalidJob("model must name a language model")
        return _description(self._models.select(model))

    def _run(
        self, operation: str, payload: Mapping[str, Any], fields: frozenset[str], should_stop: Callable[[], bool]
    ) -> dict[str, Any]:
        # An unknown field is refused, not ignored: a misspelt `instructions` would otherwise
        # refine nothing in silence.
        unknown = sorted(set(payload) - fields)
        if unknown:
            raise InvalidJob(f"Unknown field(s) for {operation}: {', '.join(unknown)}")
        duration = payload.get("duration_seconds")
        if duration is not None and (isinstance(duration, bool) or not isinstance(duration, (int, float))):
            raise InvalidJob("duration_seconds must be a number")
        if duration is not None and not 1 <= duration <= 60:
            raise InvalidJob("duration_seconds must be from 1 to 60")
        images = _images(payload.get("images"))
        references = _references(payload.get("reference_labels"))
        generation_mode = _text(payload, "generation_mode").lower()
        if generation_mode and generation_mode not in GENERATION_TASKS:
            raise InvalidJob(f"Unknown generation mode {generation_mode}. Use one of: {', '.join(GENERATION_TASKS)}.")
        request = PromptAssistRequest(
            operation=operation,
            prompt=_text(payload, "prompt"),
            instruction=_text(payload, "instruction"),
            profile=_text(payload, "profile"),
            target_model=_text(payload, "target_model"),
            target_mode=_text(payload, "target_mode").lower(),
            images=images,
            references=references,
            image_labels=check_reference_mapping(references, _labels(payload.get("image_labels")), len(images)),
            generation_mode=generation_mode,
            language_model=_text(payload, "model"),
            duration_seconds=float(duration) if duration is not None else None,
            custom_instructions=_text(payload, "custom_instructions"),
        )
        if request.profile and request.target_model:
            raise InvalidJob("Send either profile or target_model, not both.")
        if not request.target_model and not request.profile:
            raise InvalidJob("target_model must name the generation model the prompt is for, such as minimax_h3")
        return _result(self._assist.execute(request, should_stop))


def _text(payload: Mapping[str, Any], key: str) -> str:
    value = payload.get(key, "")
    if value is None:
        return ""
    if not isinstance(value, str):
        raise InvalidJob(f"{key} must be a string")
    return value


def _references(value: object) -> tuple[PromptReference, ...]:
    """The plan's reference labels, flattened in plan order.

    The caller sends the same document that `/api/v1/videos/plan` answers, so the prompt
    uses the run's own labels. A label with no attached image is media the assistant did
    not receive, and the writer is told so. `check_reference_mapping` pairs each attached
    image with its label and refuses a repeated, unknown or inconsistent explicit mapping.
    """
    if value is None:
        return ()
    if not isinstance(value, list):
        raise InvalidJob("reference_labels must be an array of {kind, labels} objects")
    references: list[PromptReference] = []
    for entry in value:
        if not isinstance(entry, Mapping):
            raise InvalidJob("reference_labels must be an array of {kind, labels} objects")
        kind = entry.get("kind")
        labels = entry.get("labels")
        if not isinstance(kind, str) or not kind.strip():
            raise InvalidJob("each reference_labels entry needs a kind")
        if not isinstance(labels, list) or not labels:
            raise InvalidJob(f"reference_labels entry {kind} needs a non-empty labels array")
        for label in labels:
            if not isinstance(label, str) or not label.strip():
                raise InvalidJob(f"reference_labels entry {kind} has an empty label")
            references.append(PromptReference(kind.strip(), label.strip()))
    if len(references) > MAX_REFERENCES:
        raise InvalidJob(f"reference_labels holds at most {MAX_REFERENCES} labels")
    return tuple(references)


def _labels(value: object) -> tuple[str, ...]:
    """`image_labels`: one plan label for each attached image, in the order of `images`."""
    if value is None:
        return ()
    if not isinstance(value, list):
        raise InvalidJob("image_labels must be an array of labels, one for each attached image")
    if len(value) > MAX_IMAGES:
        raise InvalidJob(f"image_labels holds at most {MAX_IMAGES} labels")
    labels: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise InvalidJob("each image_labels entry must be a non-empty label")
        labels.append(item.strip())
    return tuple(labels)


def _images(value: object) -> tuple[ReferenceImage, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise InvalidJob("images must be an array of base64 strings or data URLs")
    if len(value) > MAX_IMAGES:
        raise InvalidJob(f"images holds at most {MAX_IMAGES} pictures")
    return tuple(_image(_blob(item)) for item in value)


def _blob(item: object) -> str:
    """Bare base64 from a string or a data URL, which is what a browser's FileReader gives."""
    if not isinstance(item, str) or not item.strip():
        raise InvalidJob("Each picture must be a base64 string or a data URL")
    marker = "base64,"
    return item.split(marker, 1)[1].strip() if item.startswith("data:") and marker in item else item.strip()


def _image(blob: str) -> ReferenceImage:
    """Every picture becomes an upright PNG, as the image references do, so the language
    model reads what the generation model will read."""
    try:
        png = ImageImportController().normalize(decode_image_base64(blob), convert_profile=False)
        with Image.open(io.BytesIO(png)) as image:
            return ReferenceImage(png=png, width=image.width, height=image.height)
    except InvalidJob:
        raise
    except (binascii.Error, UnidentifiedImageError, OSError, ValueError, UnreadableImage) as error:
        raise UnreadableImage(f"Could not read that picture: {error}") from None


def _result(result: PromptAssistResult) -> dict[str, Any]:
    return {
        "prompt": result.prompt,
        "note": result.note,
        "operation": result.operation,
        "model": result.language_model,
        "profile": result.profile,
        "target_model": result.target_model,
        "target_mode": result.target_mode,
        "images": result.images,
        "cold_start": result.cold_start,
        "timings": {key: round(value, 3) for key, value in asdict(result.timings).items()},
        "tokens": {
            "prompt": result.prompt_tokens,
            "cached_prompt": result.cached_prompt_tokens,
            "generated": result.generated_tokens,
        },
        "peak_memory_gib": round(result.peak_memory_gib, 2) if result.peak_memory_gib is not None else None,
        "max_peak_memory_gib": (
            round(result.max_peak_memory_gib, 2) if result.max_peak_memory_gib is not None else None
        ),
        "warning": result.warning,
        "changed_sections": list(result.changed_sections),
        "diff": [{"name": section.name, "before": section.before, "after": section.after} for section in result.diff],
        "attempts": [
            {
                "index": attempt.index,
                "selected": attempt.selected,
                "prompt_tokens": attempt.prompt_tokens,
                "cached_prompt_tokens": attempt.cached_prompt_tokens,
                "generated_tokens": attempt.generated_tokens,
                "load_seconds": round(attempt.load_seconds, 3),
                "prefill_seconds": round(attempt.prefill_seconds, 3),
                "generate_seconds": round(attempt.generate_seconds, 3),
                "peak_memory_gib": (round(attempt.peak_memory_gib, 2) if attempt.peak_memory_gib is not None else None),
                "truncated": attempt.truncated,
            }
            for attempt in result.attempts
        ],
        "selected_attempt": result.selected_attempt,
    }


def _description(description: PromptAssistantDescription) -> dict[str, Any]:
    return {
        "selected": description.selected,
        "models": [
            {
                "id": entry.capabilities.backend_id,
                "name": entry.capabilities.name,
                "description": entry.capabilities.description,
                "operations": list(entry.capabilities.operations),
                "inputs": list(entry.capabilities.inputs),
                "max_images": entry.capabilities.max_images,
                "max_output_tokens": entry.capabilities.max_output_tokens,
                "engine": entry.capabilities.engine,
                "resident_gib": entry.capabilities.resident_gib,
                "stays_resident": entry.capabilities.stays_resident,
                "loaded": entry.loaded,
            }
            for entry in description.models
        ],
        "profiles": [
            {
                "id": profile.id,
                "name": profile.name,
                "target_models": list(profile.target_models),
                "source": profile.source,
                "default_mode": profile.default_mode,
                "image_mode": profile.image_mode,
                "modes": [
                    {
                        "id": mode.id,
                        "label": mode.label,
                        "documents": list(mode.documents),
                        "images": mode.images,
                        "min_images": mode.min_images,
                        "max_images": mode.max_images,
                        "picture_labels": mode.picture_labels,
                    }
                    for mode in profile.modes
                ],
            }
            for profile in description.profiles
        ],
    }
