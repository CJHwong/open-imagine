"""Read Voice requests before they reach the shared model slot."""

import base64
import binascii
import io
import math
import secrets
from collections.abc import Mapping
from dataclasses import asdict

import numpy as np
import soundfile

from studio.l1_entities.errors import InvalidJob, InvalidSetting, UnknownBackend
from studio.l1_entities.voice_job import ReferenceAudio, SpeechJob
from studio.l2_use_cases.plan_audio_use_case import PlanAudioResponse, plan_speech
from studio.l2_use_cases.run_voice_use_case import RunVoiceUseCase

MAX_AUDIO_BYTES = 32 * 1024 * 1024


class VoiceController:
    def __init__(self, run: RunVoiceUseCase, capabilities, catalog=None, switch=None):
        self._run = run
        self._capabilities = capabilities
        self._catalog = catalog
        self._switch = switch

    def _backend_id(self, payload):
        backend_id = payload.get("backend", self.active_id())
        if not isinstance(backend_id, str):
            raise InvalidJob("backend must be a nonempty Voice model id", "voice.backend")
        if not backend_id:
            raise InvalidJob("backend must be a nonempty Voice model id", "voice.backend_empty")
        return backend_id

    def _selected(self, payload):
        backend_id = self._backend_id(payload)
        return backend_id, self.model_capabilities(backend_id)

    def validate(self, payload: Mapping) -> SpeechJob:
        backend_id = self._backend_id(payload)
        return voice_job(payload, self.model_capabilities(backend_id))

    def plan(self, payload: Mapping) -> PlanAudioResponse:
        """What the run of this body would do: the run's own checks, and no run."""
        backend_id, capabilities = self._selected(payload)
        return plan_speech(backend_id, capabilities, voice_job(payload, capabilities))

    def run(self, payload: Mapping):
        backend_id, capabilities = self._selected(payload)
        return self._run.execute(voice_job(payload, capabilities), backend_id)

    def run_batch(self, payloads, completed, started, cancelled):
        backend_id, capabilities = self._selected(payloads[0])
        if len(payloads) > capabilities.max_batch:
            raise InvalidJob(
                f"A Voice batch takes at most {capabilities.max_batch} takes.",
                "voice.batch",
                high=str(capabilities.max_batch),
            )
        jobs = [voice_job(payload, capabilities) for payload in payloads]
        return self._run.execute_batch(jobs, completed, started, backend_id)

    def active_id(self):
        return self._catalog.active_id() if self._catalog is not None else self._capabilities.backend_id

    def backends(self):
        ids = self._catalog.visible_ids() if self._catalog is not None else (self.active_id(),)
        return [self._backend_record(backend_id) for backend_id in ids]

    def _backend_record(self, backend_id):
        capabilities = self.model_capabilities(backend_id)
        return {
            "id": backend_id,
            "name": capabilities.name,
            "description": capabilities.description,
            "engine": capabilities.engine,
        }

    def model_capabilities(self, backend_id=""):
        if not isinstance(backend_id, str):
            raise InvalidJob("backend must be a Voice model id", "voice.backend")
        backend_id = backend_id or self.active_id()
        if self._catalog is not None:
            return self._catalog.get(backend_id).capabilities()
        if backend_id != self._capabilities.backend_id:
            raise UnknownBackend(f"no voice backend registered as {backend_id}")
        return self._capabilities

    def switch(self, payload):
        backend_id = self._backend_id(payload)
        if self._switch is None:
            self.model_capabilities(backend_id)
            return
        self._switch.execute(backend_id)

    def capabilities(self):
        capabilities = self.model_capabilities()
        return {
            **asdict(capabilities),
            "max_reference_megabytes": 32,
            "max_seconds": capabilities.max_reference_seconds,
            "max_batch_items": capabilities.max_batch,
        }


def voice_job(payload: Mapping, capabilities) -> SpeechJob:
    if payload.get("backend", capabilities.backend_id) != capabilities.backend_id:
        raise InvalidJob(
            f"backend must be {capabilities.backend_id}", "voice.backend_match", backend=capabilities.backend_id
        )
    mode = capabilities.mode(str(payload.get("mode") or capabilities.default_mode))
    template, fields, text_template = _template_fields(payload, mode)
    text = payload.get("text", payload.get("prompt", ""))
    if template is not None and template.target == "text":
        text = text_template
    if not isinstance(text, str):
        raise InvalidJob("text must contain between 1 and 20000 characters", "setting.text", setting="text")
    if not text.strip() or len(text) > 20000:
        raise InvalidJob(
            "text must contain between 1 and 20000 characters", "setting.length", setting="text", low="1", high="20000"
        )
    for param in mode.params:
        if param.kind == "text" and param.id in payload and not isinstance(payload[param.id], str):
            raise InvalidJob(f"{param.id} must contain text", "setting.text", setting=param.id)
    options = _options(mode, payload, capabilities)
    if template is not None and template.target == "voice":
        options["voice"] = text_template
    if mode.id == "design" and not str(options.get("voice", "")).strip():
        raise InvalidJob("Describe the voice to build in Voice description.", "voice.design_voice")
    references: tuple[ReferenceAudio, ...] = (_reference(payload["reference"]),) if payload.get("reference") else ()
    mode.check_references(len(references))
    if references and references[0].seconds > capabilities.max_reference_seconds:
        high = f"{capabilities.max_reference_seconds:g}"
        limit = f"The {capabilities.name} reference must be {high} seconds or shorter."
        raise InvalidJob(
            f"{limit} {capabilities.reference_limit_note}".strip(),
            "voice.reference_seconds",
            model=capabilities.name,
            high=high,
            **_note(capabilities.reference_limit_note, f"{capabilities.backend_id}.reference"),
        )
    if template is not None and template.length_by and options.get("seconds", 0) == 0:
        options["seconds"] = _template_seconds(template, fields, next(iter(references)).seconds, mode, capabilities)
    _check_edit_call(mode, options, references, capabilities)
    seed = payload.get("seed")
    if seed is None or seed == "":
        seed = secrets.randbelow(2**32)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise InvalidJob("seed must be a whole number between 0 and 4294967295", "setting.whole", setting="seed")
    if not 0 <= seed < 2**32:
        raise InvalidJob(
            "seed must be a whole number between 0 and 4294967295",
            "setting.range",
            setting="seed",
            low="0",
            high="4294967295",
        )
    return SpeechJob(mode.id, text.strip(), seed, options, references)


def _options(mode, payload, capabilities):
    """The mode's settings. A refusal past a noted maximum names the note by a key a client's
    table holds, the backend and the setting, so the note can be written in another language."""
    try:
        return mode.parse_options({key: str(value) for key, value in payload.items() if value is not None})
    except InvalidSetting as error:
        if "note" in error.values:
            error.values["note_key"] = f"{capabilities.backend_id}.{error.values['setting']}"
        raise


def _note(note: str, key: str) -> dict[str, str]:
    """A model's limit note, and the key a page finds its translation by. A model with no note
    adds neither."""
    return {"note": note, "note_key": key} if note else {}


def _template_seconds(template, fields, reference_seconds, mode, capabilities):
    """The call length a template derives from the reference, refused with its cause past the limit."""
    specification = next(param for param in mode.params if param.id == "seconds")
    factor = fields[template.length_by]
    seconds = reference_seconds / float(factor)
    limit = specification.maximum
    if limit is not None and seconds > limit:
        length = f"{math.ceil(seconds * 10) / 10:g}"
        raise InvalidJob(
            f"At {factor}x the {template.name} template makes this {mode.id} {length} seconds long, and "
            f"{capabilities.name} {mode.id}s at most {limit:g} seconds. Choose a faster speed or a shorter "
            f"reference. {specification.limit_note}".strip(),
            "voice.template_seconds",
            factor=str(factor),
            template=template.name,
            mode=mode.id,
            seconds=length,
            model=capabilities.name,
            high=f"{limit:g}",
            **_note(specification.limit_note, f"{capabilities.backend_id}.seconds"),
        )
    return specification.parse(str(seconds))


def _check_edit_call(mode, options, references, capabilities) -> None:
    """An edit with no seconds is one call as long as its reference, so it obeys the seconds limit."""
    specification = next((param for param in mode.params if param.id == "seconds"), None)
    if mode.id != "edit" or options.get("seconds") or specification is None or specification.maximum is None:
        return
    limit = specification.maximum
    if references[0].seconds <= limit:
        return
    raise InvalidJob(
        f"An edit with no seconds runs as long as its reference, and {capabilities.name} edits at most "
        f"{limit:g} seconds. Set seconds to {limit:g} or less. {specification.limit_note}".strip(),
        "voice.edit_seconds",
        model=capabilities.name,
        high=f"{limit:g}",
        **_note(specification.limit_note, f"{capabilities.backend_id}.seconds"),
    )


def _template_fields(payload, mode):
    if "template" not in payload:
        return None, {}, ""
    template = next((item for item in mode.templates if item.name == payload["template"]), None)
    if template is None:
        raise InvalidJob("Choose an offered Voice template for this mode.", "voice.template")
    values = payload.get("template_values", {})
    if not isinstance(values, Mapping):
        raise InvalidJob("template_values must be an object.", "setting.object", setting="template_values")
    unknown = set(values) - {field.id for field in template.fields}
    if unknown:
        fields = ", ".join(sorted(map(str, unknown)))
        raise InvalidJob("Unknown template fields: " + fields, "voice.template_fields", fields=fields)
    locale = payload.get("template_locale", "en")
    if not isinstance(locale, str):
        raise InvalidJob("template_locale must be a language code", "voice.template_locale")
    translated = next((item for item in template.translations if item.locale.lower() == locale.lower()), None)
    localized_fields = {field.id: field for field in translated.fields} if translated else {}
    parsed = {}
    formatted = {}
    for field in template.fields:
        content = localized_fields.get(field.id)
        default = content.default if content and content.default is not None else field.default
        parsed[field.id] = _template_value(field, values.get(field.id, default))
        choices = dict(content.choices) if content else {}
        formatted[field.id] = choices.get(str(parsed[field.id]), parsed[field.id])
    text = translated.text if translated else template.text
    return template, parsed, text.format(**formatted)


def _template_value(field, value):
    if field.kind == "text" and not isinstance(value, str):
        raise InvalidJob(f"{field.id} must contain text.", "setting.text", setting=field.id)
    parsed = field.parse(str(value) if value is not None else None)
    if field.kind == "text" and not parsed:
        raise InvalidJob(f"Fill the {field.id} template field.", "voice.template_blank", setting=field.id)
    return parsed


def _reference(reference) -> ReferenceAudio:
    if not isinstance(reference, Mapping) or not isinstance(reference.get("wav_base64"), str):
        raise InvalidJob("reference must contain wav_base64", "voice.reference_wav")
    encoded = reference["wav_base64"].split(",")[-1]
    if len(encoded) > MAX_AUDIO_BYTES * 4 // 3 + 4:
        raise InvalidJob("The voice reference exceeds 32 MiB.", "voice.reference_size")
    try:
        raw = base64.b64decode(encoded, validate=True)
        if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
            raise ValueError("The reference is not WAV.")
        samples, rate = soundfile.read(io.BytesIO(raw), dtype="float32", always_2d=True)
    except (ValueError, binascii.Error, RuntimeError, soundfile.LibsndfileError):
        raise InvalidJob("The voice reference must contain readable audio.", "voice.reference_unreadable") from None
    seconds = len(samples) / rate
    if not 0 < seconds <= 120 or not np.isfinite(samples).all():
        raise InvalidJob(
            "The voice reference must contain at most 120 seconds of finite audio.", "voice.reference_length"
        )
    output = io.BytesIO()
    soundfile.write(output, samples.mean(axis=1), rate, format="WAV", subtype="PCM_16")
    return ReferenceAudio(output.getvalue(), seconds, rate)
