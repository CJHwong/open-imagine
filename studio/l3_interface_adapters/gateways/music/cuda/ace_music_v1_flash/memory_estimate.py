"""Calibrated memory estimate for ACE Music v1 Flash on CUDA. No engine is loaded.

Measured on the DGX Spark GB10 with 128 GiB on 2026-12-18 through Studio's operation path,
CUDA INT8 with vLLM 0.34.0 and the DSpark drafter, seed 7, default steps 16, full planning.
The peak is the fall in `MemAvailable` from the clean baseline before the first request.
"""

import base64
import binascii
import io
import math
from collections.abc import Mapping

import soundfile

# Measured peaks by mode, from the 118.21 GiB clean baseline:
#
#   mode                     peak GiB   worst row
#   generate                    26.53   instrumental start with the audio pipeline resident
#   plan                        25.30   plan start with the audio pipeline resident
#   transcribe                  18.60   first 10.5 s reference with the plan pipeline resident; fresh 6.37
#   cover                       32.80   new 10.5 s reference after the cached cover (audio pipeline resident)
#
# A fresh cover of a 63 s reference moved MemAvailable by 25.46 GiB. The audio runtime holds
# about 22 GiB resident after a generate or cover, and a new reference adds the SheetSage2
# process while that runtime stays loaded. The constants round each peak up with margin:
# 28.0 GiB for generate and plan, 34.0 for transcribe and cover. The measured references ran
# from 10.5 to 63 s, the audio from 29.84 to 174.96 s. A request outside those bounds has no
# measured figure and returns None. A supplied ABC score and guidance other than 1 are also
# unmeasured.
ACE_MUSIC_CUDA_GENERATE_GIB = 28.0
ACE_MUSIC_CUDA_PLAN_GIB = 28.0
ACE_MUSIC_CUDA_TRANSCRIBE_GIB = 34.0
ACE_MUSIC_CUDA_COVER_GIB = 34.0
ACE_MUSIC_CUDA_RESIDENT_GIB = 23.0
ACE_MUSIC_LONGEST_REFERENCE_SECONDS = 63.0
ACE_MUSIC_LONGEST_AUDIO_SECONDS = 175.0
ACE_MUSIC_TEXT_LIMIT = 4096
ACE_MUSIC_MODES = ("generate", "plan", "transcribe", "cover")


def _reference_seconds(raw: object) -> float | None:
    if not isinstance(raw, str):
        return None
    try:
        data = base64.b64decode(raw.split(",")[-1], validate=True)
        return soundfile.info(io.BytesIO(data)).duration
    except (ValueError, binascii.Error, RuntimeError, soundfile.LibsndfileError):
        return None


def _reference_ok(raw: object) -> bool:
    seconds = _reference_seconds(raw)
    return seconds is not None and 0 < seconds <= ACE_MUSIC_LONGEST_REFERENCE_SECONDS


def _bounded_duration(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(value) and 0 < value <= ACE_MUSIC_LONGEST_AUDIO_SECONDS


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "generate")
    if mode not in ACE_MUSIC_MODES:
        return None
    style = payload.get("style", "")
    lyrics = payload.get("lyrics", "")
    score = payload.get("abc", "")
    if not isinstance(style, str) or not isinstance(lyrics, str) or not isinstance(score, str):
        return None
    if len(style) + len(lyrics) > ACE_MUSIC_TEXT_LIMIT or score.strip():
        return None
    guidance = payload.get("cfg_scale", 1.0)
    if type(guidance) not in (int, float) or guidance != 1:
        return None
    if not _bounded_duration(payload.get("duration")) or not _bounded_duration(payload.get("max_duration")):
        return None
    if payload.get("loop_depth") not in (None, "", 2):
        return None
    if mode == "plan":
        return ACE_MUSIC_CUDA_PLAN_GIB
    if mode == "transcribe":
        return ACE_MUSIC_CUDA_TRANSCRIBE_GIB if _reference_ok(payload.get("reference_audio")) else None
    if mode == "cover":
        return ACE_MUSIC_CUDA_COVER_GIB if _reference_ok(payload.get("reference_audio")) else None
    return ACE_MUSIC_CUDA_GENERATE_GIB
