"""Validate composition requests before taking model memory."""

import base64
import binascii
import math
import re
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

    def run(self, payload, on_audio=None):
        job, backend = self.validate(payload), self._backend_id(payload)
        if on_audio is not None:
            return self._run.execute(job, backend, on_audio=on_audio)
        return self._run.execute(job, backend)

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
    if mode == "retake" and not capabilities.retake:
        raise InvalidJob("retake is not supported by this model", "setting.unsupported", **_field("mode"))
    if mode not in capabilities.modes and mode != "retake":
        raise InvalidJob("Music mode must be generate, plan, transcribe or cover.", "music.mode")
    instrumental = payload.get("instrumental", False)
    if type(instrumental) is not bool:
        raise InvalidJob("instrumental must be true or false", "setting.boolean", **_field("instrumental"))
    values = {}
    for name, limit, required in (
        ("style", capabilities.max_style_characters, mode not in ("transcribe", "retake")),
        ("lyrics", capabilities.max_lyrics_characters, mode not in ("transcribe", "retake") and not instrumental),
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
    combined_limit = capabilities.max_text_characters
    if (
        combined_limit is not None
        and mode not in ("transcribe", "retake")
        and len(values["style"]) + len(values["lyrics"]) > combined_limit
    ):
        raise InvalidJob(
            f"style and lyrics must total at most {combined_limit} characters",
            "setting.length",
            **_field("style", low="0", high=str(combined_limit)),
        )
    if mode in ("cover", "transcribe") and values["abc"]:
        raise InvalidJob(
            "Reference audio and a supplied ABC score cannot be used together. Render the reviewed score in Create song instead.",
            "music.reference_score",
        )
    cot = payload.get("cot", capabilities.default_planning)
    if mode in ("cover", "transcribe"):
        if cot not in ("full", "melody"):
            raise InvalidJob("cot must be full or melody", "setting.choice", **_field("cot"))
    elif cot not in capabilities.planning_modes:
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
    cfg_low, cfg_high = capabilities.cfg_scale_range
    cfg_scale = payload.get("cfg_scale", 1.0)
    cfg_message = f"cfg_scale must be a number between {cfg_low:g} and {cfg_high:g}"
    if type(cfg_scale) not in (int, float) or not math.isfinite(cfg_scale):
        raise InvalidJob(cfg_message, "setting.number", **_field("cfg_scale"))
    if not cfg_low <= cfg_scale <= cfg_high:
        raise InvalidJob(
            cfg_message,
            "setting.range",
            **_field("cfg_scale", low=f"{cfg_low:g}", high=f"{cfg_high:g}"),
        )
    duration = _plan_number(payload, "duration", capabilities.duration_range)
    max_duration = _plan_number(payload, "max_duration", capabilities.duration_range)
    bpm_range = BPM_RANGE if capabilities.plan_controls else None
    bpm = _plan_number(payload, "bpm", bpm_range)
    keyscale = _plan_text(payload, "keyscale", capabilities.plan_controls, 64)
    timesignature = _plan_text(payload, "timesignature", capabilities.plan_controls, 32)
    language = _plan_language(payload, capabilities.plan_controls)
    plan_caption = _plan_text(payload, "plan_caption", capabilities.plan_controls, 2048)
    task = payload.get("transcription_task", "melody-full")
    if task not in capabilities.transcription_tasks:
        raise InvalidJob(
            "transcription_task must be full, melody-full or melody-vocal",
            "setting.choice",
            **_field("transcription_task"),
        )
    loop_depth = _loop_depth(payload, capabilities)
    score_semitones = _score_shift(payload, "score_semitones", -12, 12, capabilities, values["abc"])
    score_octaves = _score_shift(payload, "score_octaves", -2, 2, capabilities, values["abc"])
    retake_of, retake_seconds, retake_abc_prefix = _retake(payload, mode, capabilities)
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
        sampling=_sampling(payload, capabilities),
        duration=duration,
        max_duration=max_duration,
        bpm=bpm,
        keyscale=keyscale,
        timesignature=timesignature,
        language=language,
        plan_caption=plan_caption,
        loop_depth=loop_depth,
        score_semitones=score_semitones,
        score_octaves=score_octaves,
        retake_of=retake_of,
        retake_seconds=retake_seconds,
        retake_abc_prefix=retake_abc_prefix,
        **values,
    )


BPM_RANGE = (0.08, 300.0)


def _loop_depth(payload, capabilities):
    raw = payload.get("loop_depth")
    if raw in (None, ""):
        if capabilities.loop_depths:
            return capabilities.default_loop_depth
        return None
    if not capabilities.loop_depths:
        raise InvalidJob("loop_depth is not supported by this model", "setting.unsupported", **_field("loop_depth"))
    if type(raw) is not int or raw not in capabilities.loop_depths:
        choices = ", ".join(str(value) for value in capabilities.loop_depths)
        raise InvalidJob(f"loop_depth must be one of {choices}", "setting.choice", **_field("loop_depth"))
    return raw


def _score_shift(payload, name, low, high, capabilities, score):
    raw = payload.get(name)
    if raw in (None, ""):
        return 0
    if not capabilities.score_tools:
        raise InvalidJob(f"{name} is not supported by this model", "setting.unsupported", **_field(name))
    if type(raw) is not int or not low <= raw <= high:
        raise InvalidJob(
            f"{name} must be a whole number from {low} to {high}",
            "setting.range",
            **_field(name, low=str(low), high=str(high)),
        )
    if raw and not score.strip():
        raise InvalidJob(f"{name} needs a supplied ABC score", "music.shift_score", **_field(name))
    return raw


def _retake(payload, mode, capabilities):
    if mode != "retake":
        for name in ("retake_of", "retake_seconds", "retake_abc_prefix"):
            if payload.get(name) not in (None, ""):
                raise InvalidJob(f"{name} is only valid for a retake", "setting.unsupported", **_field(name))
        return "", None, ""
    token = payload.get("retake_of", "")
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", token):
        raise InvalidJob("retake_of must name a source session", "music.retake_source", **_field("retake_of"))
    prefix = payload.get("retake_abc_prefix", "")
    if not isinstance(prefix, str) or len(prefix) > capabilities.max_score_characters:
        raise InvalidJob(
            f"retake_abc_prefix must contain 0 to {capabilities.max_score_characters} characters",
            "setting.length",
            **_field("retake_abc_prefix", low="0", high=str(capabilities.max_score_characters)),
        )
    seconds = payload.get("retake_seconds")
    has_seconds = seconds not in (None, "")
    has_prefix = bool(prefix.strip())
    if has_seconds == has_prefix:
        raise InvalidJob("A retake needs retake_seconds or retake_abc_prefix, but not both", "music.retake_kind")
    if has_seconds:
        high = capabilities.duration_range[1] if capabilities.duration_range else 600.0
        if type(seconds) is bool or type(seconds) not in (int, float) or not math.isfinite(seconds):
            raise InvalidJob("retake_seconds must be a number", "setting.number", **_field("retake_seconds"))
        if not 0 <= seconds <= high:
            raise InvalidJob(
                f"retake_seconds must be between 0 and {high:g}",
                "setting.range",
                **_field("retake_seconds", low="0", high=f"{high:g}"),
            )
        return token, float(seconds), ""
    return token, None, prefix


def _plan_number(payload, name, bounds):
    value = payload.get(name)
    if value in (None, ""):
        return None
    if bounds is None:
        raise InvalidJob(f"{name} is not supported by this model", "setting.unsupported", **_field(name))
    if type(value) is bool or type(value) not in (int, float) or not math.isfinite(value):
        raise InvalidJob(f"{name} must be a number", "setting.number", **_field(name))
    low, high = bounds
    if not low <= value <= high:
        raise InvalidJob(
            f"{name} must be between {low:g} and {high:g}",
            "setting.range",
            **_field(name, low=f"{low:g}", high=f"{high:g}"),
        )
    return float(value)


def _plan_text(payload, name, enabled, limit):
    raw = payload.get(name, "")
    if raw in (None, ""):
        return ""
    if not enabled:
        raise InvalidJob(f"{name} is not supported by this model", "setting.unsupported", **_field(name))
    if not isinstance(raw, str) or len(raw) > limit:
        raise InvalidJob(
            f"{name} must contain at most {limit} characters",
            "setting.length",
            **_field(name, low="0", high=str(limit)),
        )
    value = raw.strip()
    if re.search(r"[\r\n]|</?think>|<\|[^|]*\|>", value):
        raise InvalidJob(f"{name} must be a single value without model markers", "setting.invalid", **_field(name))
    return value


def _plan_language(payload, enabled):
    raw = payload.get("language", "")
    if raw in (None, ""):
        return ""
    if not enabled:
        raise InvalidJob("language is not supported by this model", "setting.unsupported", **_field("language"))
    if not isinstance(raw, str):
        raise InvalidJob("language must be a short code such as en", "setting.invalid", **_field("language"))
    language = raw.strip().lower()
    if not re.fullmatch(r"[a-z]{2,3}", language):
        raise InvalidJob("language must be a short code such as en", "setting.invalid", **_field("language"))
    return language


def _sampling(payload, capabilities):
    """The engine's sampling overrides, checked before any model memory is taken."""
    value = payload.get("sampling")
    if value in (None, ""):
        return {}
    if not isinstance(value, Mapping):
        raise InvalidJob("sampling must be an object", "setting.object", **_field("sampling"))
    bounds = (
        {name: (low, high) for name, low, high in capabilities.sampling_bounds}
        if capabilities.sampling_bounds
        else SAMPLING_BOUNDS
    )
    known = set(bounds) & set(capabilities.sampling_fields)
    unknown = sorted(set(value) - known)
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
        low, high = bounds[name]
        if not low <= raw <= high:
            raise InvalidJob(
                f"sampling.{name} must be between {low:g} and {high:g}",
                "setting.range",
                **_field(f"sampling.{name}", low=f"{low:g}", high=f"{high:g}"),
            )
        result[name] = raw
    return result


REFERENCE_TOO_LARGE = "Reference audio must be no larger than 32 MiB. Trim it, then try again."


def _reference(payload, mode, limit):
    name = payload.get("reference_name", "")
    if not isinstance(name, str) or len(name) > 255 or "\x00" in name:
        raise InvalidJob("reference_name must be a filename of at most 255 characters", "music.reference_name")
    encoded = payload.get("reference_audio", "")
    if not isinstance(encoded, str):
        raise InvalidJob("Reference audio must be a base64 string", "music.reference_encoded")
    if len(encoded) > ((limit + 2) // 3) * 4:  # refused before the decode takes the memory
        raise InvalidJob(REFERENCE_TOO_LARGE, "music.reference_size")
    try:
        audio = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise InvalidJob("Reference audio must be valid base64", "music.reference_base64") from None
    if len(audio) > limit:
        raise InvalidJob(REFERENCE_TOO_LARGE, "music.reference_size")
    if mode in ("transcribe", "cover") and not audio:
        raise InvalidJob("Choose a reference audio file for this mode", "music.reference_missing")
    if mode in ("generate", "plan") and audio:
        raise InvalidJob("Reference audio requires Cover song or Transcribe audio mode", "music.reference_mode")
    return audio, name
