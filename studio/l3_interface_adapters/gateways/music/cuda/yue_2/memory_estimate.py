"""Calibrated memory estimate for the two YuE2 CUDA builds. No engine is loaded.

Measured on the DGX Spark GB10, 121.7 GiB unified, one job at a time, through the studio API.
The bf16 cold run moved MemAvailable by 18.35 GiB and then idled 12.74 GiB below the baseline.
Its warm runs moved it by 6.39 for an instrumental, 2.12 for a 10 s transcription and 7.40 for
a cover, the largest 22.42 GiB from the baseline. The nvfp4 cold run moved it by 9.70 GiB and
idled 5.98 below; its warm runs moved it by 2.94 to 3.83, the largest 12.58 GiB from the
baseline. The base peaks are 23.0 and 13.0, so the default token term lands 1.5 GiB above each
measured total. A longer lyric, score or token budget adds its own small term.

From 2026-12-05 the child keeps the audio decoder on the device after the first song on a
machine that shares memory, which adds about 1 GiB to each build's idle footprint and to the
warm peak. The two constants carry that; the measured warm songs fell by about 2 s each.

On 2026-12-05 an NVFP4 sequence measured the child's own counters. The generator held 2.73 GiB
allocated after load. The first transcription took it to 5.25 allocated, of which 2.52 is the
transcriber. A cached cover then held 5.50 allocated and 5.76 reserved, so 0.26 GiB was
retained blocks. The transcriber stays for the child's life, and the post-transcription idle is
10.3 GiB on nvfp4 and 14.8 on bf16. The provider footprints carry those. The 13.0 and 23.0
peaks remain the measured worst-case admission bounds; this sequence stayed under both.

The rows cover a generate or a cover at up to the default 9000 tokens with guidance 1, a bf16
plan at its default 4096 tokens, and a transcription, which reads neither tokens nor guidance.
Past them the figure is `Bounded`: a larger token budget, a guidance other than 1 on a generate
or a cover, and an nvfp4 plan. The engine (yue2-infer 0.1.6) allocates its attention cache
once, for the prompt plus `max_tokens`, at 0.0001068 GiB a token, and a guidance other than 1
adds a second copy for the unconditioned branch. A plan runs only the score stage, which takes
no guidance. A bounded figure charges that cache for each branch, in place of the measured
token term, on the same measured peak.
"""

from collections.abc import Mapping

from studio.l2_use_cases.boundaries.memory_estimate_gateway import Bounded

YUE2_CUDA_PEAK_GIB = {"bf16": 23.0, "nvfp4": 13.0}
YUE2_CUDA_LYRIC_GIB_PER_CHARACTER = 0.002
YUE2_CUDA_STYLE_GIB_PER_CHARACTER = 0.0001
YUE2_CUDA_SCORE_GIB_PER_CHARACTER = 0.00005
YUE2_CUDA_TOKEN_GIB = 0.0001
YUE2_CUDA_CACHE_GIB_PER_TOKEN = 0.0001068
YUE2_CUDA_MODES = ("generate", "plan", "transcribe", "cover")


def estimate_peak_gib(payload: Mapping[str, object], *, quantize: str | None = "bf16") -> float | None:
    peak = YUE2_CUDA_PEAK_GIB.get(quantize)
    mode = str(payload.get("mode") or "generate")
    if peak is None or mode not in YUE2_CUDA_MODES:
        return None
    lyrics = payload.get("lyrics", "")
    style = payload.get("style", "")
    score = payload.get("abc", "")
    if not isinstance(lyrics, str) or not isinstance(style, str) or not isinstance(score, str):
        return None
    sampling = payload.get("sampling") or {}
    if not isinstance(sampling, Mapping):
        return None
    default_tokens = 4096 if mode == "plan" else 9000
    max_tokens = sampling.get("max_tokens", default_tokens)
    if type(max_tokens) is not int or not 1 <= max_tokens <= 16_000:
        return None
    guidance = payload.get("cfg_scale", 1.0)
    if type(guidance) not in (int, float):
        return None
    if mode == "transcribe":
        # The child transcribes before it reads the sampling or the guidance.
        max_tokens, guidance = default_tokens, 1
    if mode == "plan":
        guidance = 1
    text = (
        len(lyrics) * YUE2_CUDA_LYRIC_GIB_PER_CHARACTER
        + len(style) * YUE2_CUDA_STYLE_GIB_PER_CHARACTER
        + len(score) * YUE2_CUDA_SCORE_GIB_PER_CHARACTER
    )
    if guidance == 1 and max_tokens <= default_tokens and (mode != "plan" or quantize == "bf16"):
        return round(peak + text + max_tokens * YUE2_CUDA_TOKEN_GIB, 1)
    branches = 1 if guidance == 1 else 2
    return Bounded(round(peak + text + max_tokens * YUE2_CUDA_CACHE_GIB_PER_TOKEN * branches, 2))
