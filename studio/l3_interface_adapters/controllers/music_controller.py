"""Validate composition requests before taking model memory."""

import base64
import binascii
import math
import secrets
from collections.abc import Mapping
from dataclasses import asdict

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.music_job import MusicJob
from studio.l2_use_cases.plan_audio_use_case import PlanAudioResponse, plan_song

# The engine's Sampling fields, with the bounds its own constructor checks. A field the
# map does not name keeps that stage's default.
SAMPLING_BOUNDS = {
    "temperature": (0.0, 5.0),
    "top_p": (0.01, 1.0),
    "top_k": (1, 1000),
    "repetition_penalty": (0.01, 10.0),
    "penalty_window": (1, 100),
    "max_tokens": (1, 16000),
}
SAMPLING_INTEGERS = {"top_k", "penalty_window", "max_tokens"}


def _field(setting: str, **values: str) -> dict[str, str]:
    """A refused Music field's values. The workspace lets a page name the field by the word
    its Music form shows."""
    return {"setting": setting, **values, "workspace": "music"}


class MusicController:
    def __init__(self, run, catalog, switch):
        self._run, self._catalog, self._switch = run, catalog, switch

    def active_id(self):
        return self._catalog.active_id()

    def backends(self):
        return [self._backend_record(name) for name in self._catalog.visible_ids()]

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
            raise InvalidJob("backend must be a Music model id", "music.backend")
        return self._catalog.get(backend_id or self.active_id()).capabilities()

    def capabilities(self):
        return asdict(self.model_capabilities())

    def switch(self, payload):
        self._switch.execute(self._backend_id(payload))

    def _backend_id(self, payload):
        backend_id = payload.get("backend", self.active_id())
        if not isinstance(backend_id, str) or not backend_id:
            raise InvalidJob("backend must be a nonempty Music model id", "music.backend_empty")
        return backend_id

    def validate(self, payload):
        return music_job(payload, self.model_capabilities(self._backend_id(payload)))

    def plan(self, payload) -> PlanAudioResponse:
        """What the run of this body would do: the run's own checks, and no run."""
        backend_id = self._backend_id(payload)
        capabilities = self.model_capabilities(backend_id)
        return plan_song(backend_id, capabilities, music_job(payload, capabilities))

    def run(self, payload):
        return self._run.execute(self.validate(payload), self._backend_id(payload))

    def run_batch(self, payloads, completed, started, cancelled):
        backend_id = self._backend_id(payloads[0])
        capabilities = self.model_capabilities(backend_id)
        if len(payloads) > capabilities.max_batch:
            raise InvalidJob(
                f"A Music batch takes at most {capabilities.max_batch} songs.",
                "music.batch",
                high=str(capabilities.max_batch),
            )
        jobs = [music_job(payload, capabilities) for payload in payloads]
        return self._run.execute_batch(jobs, completed, started, backend_id)


def music_job(payload: Mapping, capabilities) -> MusicJob:
    if payload.get("backend", capabilities.backend_id) != capabilities.backend_id:
        raise InvalidJob(
            f"backend must be {capabilities.backend_id}", "music.backend_match", backend=capabilities.backend_id
        )
    mode = payload.get("mode", "generate")
    if mode not in capabilities.modes:
        raise InvalidJob("Music mode must be generate, plan, transcribe or cover.", "music.mode")
    instrumental = payload.get("instrumental", False)
    if type(instrumental) is not bool:
        raise InvalidJob("instrumental must be true or false", "setting.boolean", **_field("instrumental"))
    values = {}
    for name, limit, required in (
        ("style", capabilities.max_style_characters, mode != "transcribe"),
        ("lyrics", capabilities.max_lyrics_characters, mode != "transcribe" and not instrumental),
        ("abc", capabilities.max_score_characters, False),
    ):
        value = payload.get(name, "")
        if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
            low = "1" if required else "0"
            raise InvalidJob(
                f"{name} must contain {low} to {limit} characters",
                "setting.length",
                **_field(name, low=low, high=str(limit)),
            )
        values[name] = value if name == "abc" and value.strip() else value.strip()
    if mode in ("cover", "transcribe") and values["abc"]:
        raise InvalidJob(
            "Reference audio and a supplied ABC score cannot be used together. Render the reviewed score in Create song instead.",
            "music.reference_score",
        )
    cot = payload.get("cot", capabilities.default_planning)
    if cot not in capabilities.planning_modes:
        raise InvalidJob("cot must be full, melody or off", "setting.choice", **_field("cot"))
    if values["abc"].strip() and cot == "off":
        raise InvalidJob("A supplied score needs full or melody planning.", "music.score_planning")
    if mode == "plan" and cot == "off":
        raise InvalidJob("Compose score needs melody or full planning.", "music.plan_planning")
    if instrumental and cot == "off":
        raise InvalidJob("Instrumental music needs melody or full planning.", "music.instrumental_planning")
    steps = payload.get("steps", capabilities.default_steps)
    if type(steps) is not int or steps not in capabilities.synthesis_steps:
        raise InvalidJob("steps must be 8, 16 or 32", "setting.choice", **_field("steps"))
    cfg_scale = payload.get("cfg_scale", 1.0)
    if type(cfg_scale) not in (int, float) or not math.isfinite(cfg_scale):
        raise InvalidJob("cfg_scale must be a number between 0 and 5", "setting.number", **_field("cfg_scale"))
    if not 0 <= cfg_scale <= 5:
        raise InvalidJob(
            "cfg_scale must be a number between 0 and 5", "setting.range", **_field("cfg_scale", low="0", high="5")
        )
    task = payload.get("transcription_task", "melody-full")
    if task not in capabilities.transcription_tasks:
        raise InvalidJob(
            "transcription_task must be full, melody-full or melody-vocal",
            "setting.choice",
            **_field("transcription_task"),
        )
    reference, reference_name = _reference(payload, mode, capabilities.max_reference_bytes)
    seed = payload.get("seed")
    if seed is None or seed == "":
        seed = secrets.randbelow(2**32)
    if type(seed) is not int:
        raise InvalidJob("seed must be a whole number between 0 and 4294967295", "setting.whole", **_field("seed"))
    if not 0 <= seed < 2**32:
        raise InvalidJob(
            "seed must be a whole number between 0 and 4294967295",
            "setting.range",
            **_field("seed", low="0", high="4294967295"),
        )
    return MusicJob(
        seed=seed,
        cot=cot,
        mode=mode,
        instrumental=instrumental,
        steps=steps,
        cfg_scale=float(cfg_scale),
        transcription_task=task,
        reference_audio=reference,
        reference_name=reference_name,
        sampling=_sampling(payload),
        **values,
    )


def _sampling(payload):
    """The engine's sampling overrides, checked before any model memory is taken."""
    value = payload.get("sampling")
    if value in (None, ""):
        return {}
    if not isinstance(value, Mapping):
        raise InvalidJob("sampling must be an object", "setting.object", **_field("sampling"))
    unknown = sorted(set(value) - set(SAMPLING_BOUNDS))
    if unknown:
        raise InvalidJob(
            f"sampling has no field named {unknown[0]}", "setting.field", **_field("sampling", field=unknown[0])
        )
    result = {}
    for name, raw in value.items():
        if type(raw) is bool or type(raw) not in (int, float) or not math.isfinite(raw):
            raise InvalidJob(f"sampling.{name} must be a number", "setting.number", **_field(f"sampling.{name}"))
        if name in SAMPLING_INTEGERS and type(raw) is not int:
            raise InvalidJob(f"sampling.{name} must be a whole number", "setting.whole", **_field(f"sampling.{name}"))
        low, high = SAMPLING_BOUNDS[name]
        if not low <= raw <= high:
            raise InvalidJob(
                f"sampling.{name} must be between {low:g} and {high:g}",
                "setting.range",
                **_field(f"sampling.{name}", low=f"{low:g}", high=f"{high:g}"),
            )
        result[name] = raw
    return result


def _reference(payload, mode, limit):
    name = payload.get("reference_name", "")
    if not isinstance(name, str) or len(name) > 255 or "\x00" in name:
        raise InvalidJob("reference_name must be a filename of at most 255 characters", "music.reference_name")
    encoded = payload.get("reference_audio", "")
    if not isinstance(encoded, str) or len(encoded) > ((limit + 2) // 3) * 4:
        raise InvalidJob("Reference audio must be base64 and no larger than 32 MiB", "music.reference_encoded")
    try:
        audio = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise InvalidJob("Reference audio must be valid base64", "music.reference_base64") from None
    if len(audio) > limit:
        raise InvalidJob("Reference audio must be no larger than 32 MiB", "music.reference_size")
    if mode in ("transcribe", "cover") and not audio:
        raise InvalidJob("Choose a reference audio file for this mode", "music.reference_missing")
    if mode in ("generate", "plan") and audio:
        raise InvalidJob("Reference audio requires Cover song or Transcribe audio mode", "music.reference_mode")
    return audio, name
