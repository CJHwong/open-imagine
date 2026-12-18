"""Calibrated memory estimate for ACE Music v1 Flash on MLX. No engine is loaded.

Measured on the office M5 Pro with 64 GiB on 2026-12-18 through Studio's operation path,
MLX 4-bit, seed 7, default steps 16, full planning. The peak is the process-tree footprint
ledger, the sum of each process's own lifetime peak while it is alive. The available drop
is the fall in `vm_stat` free plus inactive pages.
"""

import base64
import binascii
import io
import math
from collections.abc import Mapping

import soundfile

# Measured ledger peaks by mode, with the highest row under each:
#
#   mode                     ledger GiB   worst row
#   generate                     13.037   instrumental, 123.08 s audio
#   plan                          6.198   plan_short, 744 score characters
#   transcribe                   17.356   first 10 s reference (plan pipeline resident); fresh 63 s row 15.077
#   cover                        24.091   new 10.5 s reference after the cached cover (audio pipeline resident)
#
# The available drops were 8.45 for the first generate, 14.63 for the first transcribe and
# 11.33 for the new-reference cover. The constants round each ledger peak up with margin:
# 14.0, 7.0, 18.0 and 25.0 GiB. The measured references ran from 10.5 to 63 s, the audio
# from 29.84 to 123.08 s. A request outside those bounds has no measured figure and returns
# None. A supplied ABC score and guidance other than 1 are also unmeasured.
ACE_MUSIC_MLX_GENERATE_GIB = 14.0
ACE_MUSIC_MLX_PLAN_GIB = 7.0
ACE_MUSIC_MLX_TRANSCRIBE_GIB = 18.0
ACE_MUSIC_MLX_COVER_GIB = 25.0
ACE_MUSIC_MLX_RESIDENT_GIB = 14.0
ACE_MUSIC_LONGEST_REFERENCE_SECONDS = 63.0
ACE_MUSIC_LONGEST_AUDIO_SECONDS = 124.0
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
        return ACE_MUSIC_MLX_PLAN_GIB
    if mode == "transcribe":
        return ACE_MUSIC_MLX_TRANSCRIBE_GIB if _reference_ok(payload.get("reference_audio")) else None
    if mode == "cover":
        return ACE_MUSIC_MLX_COVER_GIB if _reference_ok(payload.get("reference_audio")) else None
    return ACE_MUSIC_MLX_GENERATE_GIB
