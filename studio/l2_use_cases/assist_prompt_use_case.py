"""Enhance or refine a prompt with the selected language model and the target's guide.

The order is the cheap checks first, then the GPU. Every refusal (an unknown model, an
operation the model does not serve, pictures for a text-only model, a mode the guide does
not have) happens before the lock and before any weights load, so a wrong request costs
nothing and frees no other model.

The language model is one more model in the shared memory slot. It loads from the prepared
folder on the first request and stays resident after it, so the next request is a warm start.
A run of another model claims the slot and frees it, as it frees any idle model.
"""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

from studio.l1_entities.errors import BackendBusy, Cancelled, InvalidJob, UnknownBackend, UnsupportedInput
from studio.l1_entities.image_job import ReferenceImage
from studio.l1_entities.language_capabilities import ENHANCE, OPERATIONS, REFINE, LanguageCapabilities
from studio.l1_entities.prompt_assistance import (
    LanguageAttempt,
    LanguageReply,
    PromptAssistRequest,
    PromptAssistResult,
    PromptAssistTimings,
    PromptSectionDiff,
    check_reference_mapping,
)
from studio.l1_entities.prompt_profile import ProfileMode, PromptProfile
from studio.l2_use_cases.boundaries.language_model_catalog_gateway import LanguageModelCatalogGateway
from studio.l2_use_cases.boundaries.language_model_gateway import LanguageModelGateway
from studio.l2_use_cases.boundaries.model_residency_gateway import ModelResidencyGateway
from studio.l2_use_cases.boundaries.operation_gateway import OperationGateway
from studio.l2_use_cases.boundaries.prompt_profile_gateway import PromptProfileGateway
from studio.l2_use_cases.prompt_assistant_instructions import (
    GENERATION_TASKS,
    allowed_labels,
    asks_for_replacement,
    checked_labels,
    clean_answer,
    malformed_dialogue_tags,
    malformed_warning,
    merge_sections,
    missing_text,
    missing_text_warning,
    quoted_lines,
    section_diff,
    section_names,
    split_change_note,
    stray_label_warning,
    stray_labels,
    system_text,
    tagged_lines,
    unnamed_sections,
    unnamed_sections_warning,
    user_text,
)

MAX_PROMPT_CHARACTERS = 20_000
# The caller's own rules go into each request, after the guide. A short text keeps the
# rules of the operation in front of a small model.
MAX_CUSTOM_INSTRUCTIONS_CHARACTERS = 2_000


@dataclass(frozen=True)
class _Answer:
    """A cleaned answer and the structural facts of a sectioned Refine."""

    prompt: str
    note: str
    changed_sections: tuple[str, ...] = ()
    diff: tuple[PromptSectionDiff, ...] = ()


@dataclass(frozen=True)
class _Problems:
    """What a check finds in an answer, and the order that decides a retry."""

    missing: tuple[str, ...]
    malformed: bool
    unnamed: tuple[str, ...]
    stray: tuple[str, ...] = ()
    """The file labels and task types the answer holds with no file behind them."""

    @property
    def validity(self) -> tuple[int, int]:
        """Fewer protected-text and tag problems first, then fewer unnamed changes."""
        return (len(self.missing) + int(self.malformed) + len(self.stray), len(self.unnamed))


class AssistPromptUseCase:
    def __init__(
        self,
        catalog: LanguageModelCatalogGateway,
        profiles: PromptProfileGateway,
        residency: ModelResidencyGateway,
        engine_lock: threading.Lock,
        clock: Callable[[], float] = time.monotonic,
        operations: OperationGateway | None = None,
    ):
        self._catalog = catalog
        self._profiles = profiles
        self._residency = residency
        self._engine_lock = engine_lock
        self._clock = clock
        self._operations = operations

    def execute(
        self, request: PromptAssistRequest, should_stop: Callable[[], bool] = lambda: False
    ) -> PromptAssistResult:
        # The mapping is checked before any model, guide or lock is touched. A plan with one
        # picture keeps the simple order contract; a plan with more asks for an explicit
        # label for each attached image rather than pairing by position in silence.
        request = replace(
            request,
            image_labels=check_reference_mapping(request.references, request.image_labels, len(request.images)),
        )
        model_id, model = self._model(request)
        profile, mode = self._target(request)
        # A caller that left takes no slot and frees no model.
        if should_stop():
            raise Cancelled("stopped before writing the prompt")
        if self._operations is None:
            return self._locked(request, model_id, model, profile, mode, should_stop)
        # A synchronous request takes the same slot as a run through the operation queue.
        # While a queued or running operation owns it, this answers 409 and evicts nothing.
        result: list[PromptAssistResult] = []

        def action() -> None:
            result.append(self._locked(request, model_id, model, profile, mode, should_stop))

        self._operations.exclusive(action)
        return result[0]

    def _locked(
        self,
        request: PromptAssistRequest,
        model_id: str,
        model: LanguageModelGateway,
        profile: PromptProfile,
        mode: ProfileMode,
        should_stop: Callable[[], bool],
    ) -> PromptAssistResult:
        if not self._engine_lock.acquire(blocking=False):
            raise BackendBusy("The model is busy. Wait for it, or cancel the active operation.", "model.busy")
        try:
            return self._run(request, model_id, model, profile, mode, should_stop)
        finally:
            self._engine_lock.release()

    def _model(self, request: PromptAssistRequest) -> tuple[str, LanguageModelGateway]:
        if request.operation not in OPERATIONS:
            raise InvalidJob(f"operation must be one of {', '.join(OPERATIONS)}")
        if not request.prompt.strip():
            raise InvalidJob("Write a prompt first." if request.operation == ENHANCE else "Send the prompt to refine.")
        if len(request.prompt) > MAX_PROMPT_CHARACTERS or len(request.instruction) > MAX_PROMPT_CHARACTERS:
            raise InvalidJob(f"A prompt or an instruction holds at most {MAX_PROMPT_CHARACTERS} characters.")
        if len(request.custom_instructions) > MAX_CUSTOM_INSTRUCTIONS_CHARACTERS:
            raise InvalidJob(f"custom_instructions holds at most {MAX_CUSTOM_INSTRUCTIONS_CHARACTERS} characters.")
        if request.generation_mode and request.generation_mode not in GENERATION_TASKS:
            raise InvalidJob(
                f"Unknown generation mode {request.generation_mode}. Use one of: {', '.join(GENERATION_TASKS)}."
            )
        if request.operation == REFINE and not request.instruction.strip():
            raise InvalidJob("Refine needs an instruction: say what to change.")
        model_id = request.language_model or self._catalog.active_id()
        if not model_id:
            raise InvalidJob("This studio offers no language model.")
        try:
            model = self._catalog.get(model_id)
        except UnknownBackend:
            raise InvalidJob(
                f"No language model called {model_id}. Offered: {', '.join(self._catalog.ids())}"
            ) from None
        capabilities = model.capabilities()
        if request.operation not in capabilities.operations:
            raise InvalidJob(f"{capabilities.name} does not {request.operation} prompts.")
        if request.images and not capabilities.reads_images:
            readers = [one for one in self._catalog.ids() if self._catalog.get(one).capabilities().reads_images]
            hint = f" Models that read pictures: {', '.join(readers)}." if readers else ""
            raise UnsupportedInput(
                f"{capabilities.name} reads text only, and the request carries "
                f"{len(request.images)} picture(s). The studio does not drop them.{hint}"
            )
        if len(request.images) > capabilities.max_images:
            raise InvalidJob(f"{capabilities.name} reads at most {capabilities.max_images} pictures in one request.")
        return model_id, model

    def _target(self, request: PromptAssistRequest) -> tuple[PromptProfile, ProfileMode]:
        if request.profile:
            profile = next((one for one in self._profiles.profiles() if one.id == request.profile), None)
            if profile is None:
                raise InvalidJob(f"Unknown prompt profile {request.profile}.")
        else:
            profile = self._profiles.profile_for(request.target_model)
        if profile is None:
            covered = sorted({target for one in self._profiles.profiles() for target in one.target_models})
            raise InvalidJob(
                f"No prompt profile covers {request.target_model or 'an unnamed target model'}. "
                f"Covered: {', '.join(covered)}"
            )
        mode_id = request.target_mode or (profile.image_mode if request.images else profile.default_mode)
        try:
            mode = profile.mode(mode_id)
        except KeyError:
            raise InvalidJob(
                f"{profile.name} has no mode {mode_id}. Modes: {', '.join(one.id for one in profile.modes)}"
            ) from None
        if request.images and not mode.takes_images:
            raise UnsupportedInput(f"{mode.id.upper()} takes no pictures. Send none, or choose another mode.")
        if len(request.images) > mode.max_images:
            raise InvalidJob(f"{mode.id.upper()} takes at most {mode.max_images} pictures.")
        # A request can come without its pictures: the model reads text only, or the caller
        # keeps them back for a fast answer from the prefix cache. The model still writes in
        # the structure of the mode, such as the subject definitions of Ref2VA. A request that
        # sends pictures sends all that the mode needs.
        if request.images and len(request.images) < mode.min_images:
            raise InvalidJob(
                f"{mode.id.upper()} needs {mode.min_images} picture(s); the request carries {len(request.images)}."
            )
        return profile, mode

    def _run(
        self,
        request: PromptAssistRequest,
        model_id: str,
        model: LanguageModelGateway,
        profile: PromptProfile,
        mode: ProfileMode,
        should_stop: Callable[[], bool],
    ) -> PromptAssistResult:
        started = self._clock()
        # The guide is read before the claim: a guide that is not prepared frees no model.
        guide = self._profiles.guide(profile.id, mode.id)
        if should_stop():
            raise Cancelled("stopped before writing the prompt")
        capabilities = model.capabilities()
        # A prompt with named sections: the model writes the sections that change only.
        existing = request.prompt.strip()
        sections = section_names(existing) if request.operation == REFINE else ()
        system = system_text(request.operation, guide, bool(sections), request.custom_instructions)
        user = user_text(
            request.operation,
            request.prompt,
            request.instruction,
            mode,
            len(request.images),
            request.duration_seconds,
            request.references,
            sections,
            request.image_labels,
            request.generation_mode,
        )
        # The claim frees the models this one does not fit beside, and keeps this one if it
        # is already resident: that is what makes a second request a warm start.
        self._residency.claim(model_id)
        cold = not model.is_loaded()
        released = False

        def release() -> None:
            """Free the claimed model once, on the first exit path that needs it."""
            nonlocal released
            if not released:
                self._residency.release_active()
                released = True

        try:
            reply = self._generate(model, capabilities, system, user, request.images, should_stop)
        except Exception:
            # A failed inference may leave the engine in any state, so it goes.
            release()
            raise
        if reply.truncated:
            release()
            raise InvalidJob(
                f"{capabilities.name} reached its {capabilities.max_output_tokens}-token answer budget before the end "
                "of the prompt. Raise max_tokens in its studio.toml section, or ask for a shorter clip."
            )
        try:
            answer = self._answer(request.operation, capabilities, existing, sections, reply.text)
        except InvalidJob:
            # An answer with no prompt, or no changed section, frees the claimed model.
            release()
            raise
        protected = list(quoted_lines(request.prompt, request.instruction))
        if request.operation == REFINE and not asks_for_replacement(request.instruction):
            protected += [line for line in tagged_lines(request.prompt) if line not in protected]
        # A file label that neither the request text nor the plan names has no file behind it: the
        # model made it up from the guide's examples. The same holds for a task type that needs
        # such a file.
        labels = checked_labels(mode)
        named = allowed_labels(
            tuple(label.name for label in labels), request.prompt, request.instruction, request.references
        )

        def check(candidate: _Answer) -> _Problems:
            found = self._problems(candidate, protected, request.instruction, sections)
            return replace(found, stray=stray_labels(candidate.prompt, labels, named))

        problems = check(answer)
        replies = [reply]
        selected = 0
        selected_answer = answer
        # A caller that left gets no retry: a retry that it stops would free the model.
        if (problems.missing or problems.malformed or problems.stray) and not should_stop():
            # One retry with the same request. A model that translated a quoted text, or left a
            # <d> tag mismatched, may fix it the second time.
            try:
                retry = self._generate(model, capabilities, system, user, request.images, should_stop)
            except Cancelled:
                # A caller that left gets no answer, even though the first reply was usable.
                release()
                raise
            except Exception:
                # The failed retry frees the model; the first answer still returns.
                release()
                retry = None
            if retry is not None:
                replies.append(retry)
                retry_answer = self._candidate(request.operation, capabilities, existing, sections, retry)
                if retry_answer is not None:
                    retry_problems = check(retry_answer)
                    # A retry that is not strictly more valid does not replace a usable
                    # first answer. Equal is not better.
                    if retry_problems.validity < problems.validity:
                        selected = len(replies) - 1
                        selected_answer = retry_answer
                        problems = retry_problems
        # Release only now: a nonresident model stays claimed through the one retry, so
        # the second generate runs inside the same residency the first one took.
        if not capabilities.stays_resident:
            release()
        warnings = []
        if problems.missing:
            warnings.append(missing_text_warning(problems.missing))
        elif problems.malformed:
            warnings.append(malformed_warning())
        if problems.stray:
            warnings.append(stray_label_warning(problems.stray))
        if problems.unnamed:
            warnings.append(unnamed_sections_warning(problems.unnamed))
        selected_reply = replies[selected]
        peak_memory = [one.peak_memory_gib for one in replies if one.peak_memory_gib is not None]
        return PromptAssistResult(
            prompt=selected_answer.prompt,
            note=selected_answer.note,
            operation=request.operation,
            language_model=model_id,
            profile=profile.id,
            target_model=request.target_model,
            target_mode=mode.id,
            cold_start=cold,
            timings=PromptAssistTimings(
                load_seconds=selected_reply.load_seconds,
                prefill_seconds=selected_reply.prefill_seconds,
                generate_seconds=selected_reply.generate_seconds,
                total_seconds=self._clock() - started,
            ),
            prompt_tokens=selected_reply.prompt_tokens,
            cached_prompt_tokens=selected_reply.cached_prompt_tokens,
            generated_tokens=selected_reply.generated_tokens,
            images=len(request.images),
            peak_memory_gib=selected_reply.peak_memory_gib,
            warning=" ".join(warnings),
            changed_sections=selected_answer.changed_sections,
            diff=selected_answer.diff,
            attempts=tuple(
                LanguageAttempt(
                    index=index,
                    selected=index == selected,
                    prompt_tokens=one.prompt_tokens,
                    cached_prompt_tokens=one.cached_prompt_tokens,
                    generated_tokens=one.generated_tokens,
                    load_seconds=one.load_seconds,
                    prefill_seconds=one.prefill_seconds,
                    generate_seconds=one.generate_seconds,
                    peak_memory_gib=one.peak_memory_gib,
                    truncated=one.truncated,
                )
                for index, one in enumerate(replies)
            ),
            selected_attempt=selected,
            max_peak_memory_gib=max(peak_memory) if peak_memory else None,
        )

    @staticmethod
    def _candidate(
        operation: str,
        capabilities: LanguageCapabilities,
        existing: str,
        sections: tuple[str, ...],
        reply: LanguageReply,
    ) -> _Answer | None:
        """The retry's answer when it holds a prompt, or None when it cannot be selected."""
        if reply.truncated:
            return None
        try:
            return AssistPromptUseCase._answer(operation, capabilities, existing, sections, reply.text)
        except InvalidJob:
            # An answer with no prompt or no change is not a candidate.
            return None

    @staticmethod
    def _problems(answer: _Answer, protected: list[str], instruction: str, sections: tuple[str, ...]) -> _Problems:
        return _Problems(
            missing=missing_text(answer.prompt, tuple(protected)),
            malformed=malformed_dialogue_tags(answer.prompt),
            unnamed=unnamed_sections(answer.changed_sections, instruction) if sections else (),
        )

    @staticmethod
    def _answer(
        operation: str, capabilities: LanguageCapabilities, existing: str, sections: tuple[str, ...], text: str
    ) -> _Answer:
        """The prompt, note and section diff of an answer, or a refusal of an answer with no prompt."""
        prompt, note = clean_answer(text), ""
        if operation == REFINE:
            # The note is an account for the user. It is not a part of the prompt.
            prompt, note = split_change_note(prompt)
        changed: tuple[str, ...] = ()
        diff: tuple[PromptSectionDiff, ...] = ()
        if sections and prompt:
            prompt, changed = merge_sections(existing, prompt)
            if not changed:
                raise InvalidJob(
                    f"{capabilities.name} changed no section of the prompt. Say the change in other words, "
                    "or try another model."
                )
            diff = section_diff(existing, prompt, sections)
            changed = tuple(one.name for one in diff)
        if not prompt:
            raise InvalidJob(f"{capabilities.name} returned an empty prompt. Try again, or try another model.")
        return _Answer(prompt, note, changed, diff)

    def _generate(
        self,
        model: LanguageModelGateway,
        capabilities: LanguageCapabilities,
        system: str,
        user: str,
        images: tuple[ReferenceImage, ...],
        should_stop: Callable[[], bool],
    ) -> LanguageReply:
        # The gateway loads inside its generate, in one call on the GPU thread, so no release
        # for another request can land between the load and the first token. The caller
        # frees the model on a failure, so a retry can run inside the same claim.
        return model.generate(system, user, images, capabilities.max_output_tokens, should_stop)
