"""What ACE Music v1 Flash offers when it runs on CUDA.

The numbers come from the pinned engine's own options: midpoint with 16 steps, guidance
from 1, and a combined caption and lyric limit of 4096 characters. Only the measured INT8
vLLM build declares a time estimate; the INT4 and BF16 builds stay without one.
"""

from studio.l1_entities.music_capabilities import MusicCapabilities, MusicEstimate

MAX_TEXT_CHARACTERS = 4096

# Measured on the DGX Spark GB10 with 128 GiB on 2026-12-18 through Studio's operation path,
# CUDA INT8 with vLLM 0.34.0 and the DSpark drafter, seed 7, default steps 16, full
# planning, one seed per case. Mode switches load a new pipeline, so the wall times below
# are warm figures with the preparing stage removed:
#
#   generate,  33 lyric characters     25.08 s,  29.84 s audio (first run 62.18 s, 37.1 s load)
#   generate, 250 lyric characters     61.18 s,  79.16 s audio
#   generate, instrumental, 0 chars   127.4 s, 174.96 s audio (168.48 s with a 41.1 s pipeline switch)
#   plan, warm                         11.0 s (51.12 s with a 40.1 s plan pipeline load)
#   transcribe, 10.5 s reference       21.07 s; 63 s reference 21.13 s (the 16 s SheetSage2 load dominates)
#   cover, 10.5 s new reference        29.1 s (50.13 s with a 39.1 s audio pipeline load); 63 s reference 86.35 s
#
# The line through the two warm lyric runs gives 19.6 s plus 0.1664 s per lyric character.
# The instrumental row costs 107.8 s more than that line at zero characters. Plan, cover
# and transcribe carry one warm figure each; model load is not in these figures. A cover
# cache hit returns its score in 1.02 s.
ESTIMATE = MusicEstimate(
    generate_base_seconds=19.6,
    generate_seconds_per_lyric_character=0.1664,
    instrumental_extra_seconds=107.8,
    plan_seconds=11.0,
    cover_seconds=29.1,
    transcribe_seconds=21.1,
)

ESTIMATES = {"CUDA INT8": ESTIMATE}


def badge_for(bits: int, lm_backend: str) -> str:
    if lm_backend == "transformers" or bits == 16:
        return "CUDA BF16"
    return f"CUDA INT{bits}"


def ace_music_capabilities(
    badge: str = "CUDA INT8", engine: str = "cuda", sheetsage2: bool = False
) -> MusicCapabilities:
    return MusicCapabilities(
        "ace_music_v1_flash",
        "ACE Music v1 Flash",
        badge,
        description="Local songs with a plan, an optional ABC score and 48 kHz stereo audio.",
        modes=("generate", "plan", "transcribe", "cover") if sheetsage2 else ("generate", "plan"),
        synthesis_steps=(8, 16, 32),
        default_steps=16,
        planning_modes=("full", "off"),
        default_planning="full",
        max_style_characters=MAX_TEXT_CHARACTERS,
        max_lyrics_characters=MAX_TEXT_CHARACTERS,
        max_text_characters=MAX_TEXT_CHARACTERS,
        sampling_fields=("temperature", "top_p", "top_k", "repetition_penalty", "penalty_window"),
        cfg_scale_range=(1.0, 20.0),
        sampling_bounds=(
            ("temperature", 0.05, 2.0),
            ("top_p", 0.01, 1.0),
            ("top_k", 1, 1000),
            ("repetition_penalty", 1.0, 2.0),
            ("penalty_window", 0, 100),
        ),
        plan_controls=True,
        duration_range=(0.08, 600.0),
        loading_note="Download the ACE Music weights before generating.",
        estimate=ESTIMATES.get(badge),
        engine=engine,
        streaming=True,
        retake=True,
        loop_depths=(1, 2, 3),
        default_loop_depth=2,
        score_tools=True,
        prompt_examples=True,
    )
