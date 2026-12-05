"""Calibrated memory estimate for yue2. No engine is loaded."""

import base64
import binascii
import io
from collections.abc import Mapping

import soundfile

GIB = 1024**3

# YuE2's active weight files total 9.7 GB. A short 8-step song used 4.5 GiB
# of system headroom. The weight floor and input terms below are conservative.
#
# Measured again on 2026-11-12, office M5 Pro, 64 GiB, one seed per case:
#
#   case             drop GiB   footprint GiB   seconds
#   generate short      3.84       36.02         160.2
#   generate long       3.84       36.02         237.9
#   generate inst.      4.48       36.02         283.2
#   plan short          3.20       35.40          10.1
#
# The drop is small because the server already held the weights. The 10 GiB
# floor is the 9.7 GB of weight files, which a cold run must load.
YUE2_WEIGHT_FLOOR_GIB = 10.0
# The worker releases the generator before a transcription, so a transcribe peak is the
# transcriber alone. The 2026-12-05 matrix measured 4.5, 24.5, 60 and 115-second references
# across full, melody-full and melody-vocal. The highest system-headroom drop was 4.74 GiB on
# the first case, the load included; the child's MLX peak was 4.14 GiB and the process-tree
# RSS peak 5.63 GiB. The peak did not grow with the reference length in that range. On
# 2026-12-06 a 114-second song on a fresh child, the load included, read 4.98 to 5.67 GiB in
# eight runs; the same song on a warm child read 3.80 to 4.14. 6.0 stays above every row. A
# longer reference has no estimate, and a cover with one has none either, because a cache
# miss runs the same transcriber. The RSS is not the admission figure. The 16 GiB limit was
# the older worker's.
YUE2_TRANSCRIPTION_LIMIT_GIB = 6.0
MEASURED_TRANSCRIPTION_REFERENCE_SECONDS = 115.0


def _transcription_reference_seconds(raw: object) -> float | None:
    """The reference duration, from the base64 WAV the music API carries."""
    if not isinstance(raw, str):
        return None
    try:
        data = base64.b64decode(raw.split(",")[-1], validate=True)
        return soundfile.info(io.BytesIO(data)).duration
    except (ValueError, binascii.Error, RuntimeError, soundfile.LibsndfileError):
        return None


def estimate_peak_gib(payload: Mapping[str, object]) -> float | None:
    mode = str(payload.get("mode") or "generate")
    if mode == "transcribe":
        reference = _transcription_reference_seconds(payload.get("reference_audio"))
        if reference is None or reference > MEASURED_TRANSCRIPTION_REFERENCE_SECONDS:
            return None
        return YUE2_TRANSCRIPTION_LIMIT_GIB
    if mode not in ("generate", "plan", "cover"):
        return None
    lyrics = payload.get("lyrics", "")
    style = payload.get("style", "")
    score = payload.get("abc", "")
    if not isinstance(lyrics, str) or not isinstance(style, str) or not isinstance(score, str):
        return None
    if len(lyrics) > 20_000 or len(style) > 4_000 or len(score) > 100_000:
        return None
    sampling = payload.get("sampling") or {}
    if not isinstance(sampling, Mapping):
        return None
    default_tokens = 4096 if mode == "plan" else 9000
    max_tokens = sampling.get("max_tokens", default_tokens)
    if type(max_tokens) is not int or not 1 <= max_tokens <= 16_000:
        return None
    generation_peak = (
        YUE2_WEIGHT_FLOOR_GIB + len(lyrics) * 0.00025 + len(style) * 0.0001 + len(score) * 0.00005 + max_tokens * 0.0001
    )
    if payload.get("instrumental") is True:
        generation_peak += 2.0
    if mode == "cover":
        # A cover transcribes its reference on a cache miss, and the worker releases the
        # generator first. The transcription bound covers references up to 115 seconds;
        # a longer or unreadable one has no measured bound, so the whole cover has none.
        # A cached reference skips the transcriber, but the estimate cannot see the cache,
        # and an unmeasured run still runs with its coverage named.
        reference = payload.get("reference_audio")
        if reference is not None and not _bounded_reference(reference):
            return None
        return max(YUE2_TRANSCRIPTION_LIMIT_GIB, generation_peak)
    return generation_peak


def _bounded_reference(raw: object) -> bool:
    seconds = _transcription_reference_seconds(raw)
    return seconds is not None and seconds <= MEASURED_TRANSCRIPTION_REFERENCE_SECONDS
