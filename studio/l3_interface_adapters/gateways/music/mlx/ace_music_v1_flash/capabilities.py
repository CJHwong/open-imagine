"""What ACE Music v1 Flash offers when it runs on MLX.

The numbers come from the pinned engine's own options: midpoint with 16 steps, guidance
from 1, and a combined caption and lyric limit of 4096 characters.
"""

from studio.l1_entities.music_capabilities import MusicCapabilities, MusicEstimate

MAX_TEXT_CHARACTERS = 4096

# Measured on the office M5 Pro with 64 GiB on 2026-12-18 through Studio's operation path,
# MLX 4-bit, seed 7, default steps 16, full planning, one seed per case. Warm runs:
#
#   generate,  33 lyric characters     16.18 s,  29.84 s audio
#   generate, 250 lyric characters     32.33 s,  71.00 s audio
#   generate, instrumental, 0 chars   60.53 s, 123.08 s audio
#   plan, warm                          5.07 s (4.20 s active)
#   transcribe, 10.5 s reference        9.13 s; 63 s reference 11.21 s
#   cover, 10 s reference cached        9.13 s; new 10.5 s reference 21.24 s; new 63 s reference 39.47 s
#
# The song length follows the model's plan, so the line through the two warm lyric runs gives
# 13.7 s plus 0.0745 s per lyric character. The instrumental row, 123.08 s of audio, costs
# 46.8 s more than that line at zero characters. Plan, cover and transcribe run whole stages
# rather than a song, so each carries one measured figure: plan is warm, transcribe is the
# mean of 10.5 s and 63 s cache misses (9.1 and 11.2 s), and cover is the new 10.5 s reference
# (a cached reference and a 63 s reference differed, at 9.1 and 39.5 s). Model load is not in
# these figures. A cold first generate took 17.26 s on the same machine.
ESTIMATE = MusicEstimate(
    generate_base_seconds=13.7,
    generate_seconds_per_lyric_character=0.0745,
    instrumental_extra_seconds=46.8,
    plan_seconds=5.1,
    cover_seconds=21.2,
    transcribe_seconds=10.2,
)


def ace_music_capabilities(
    badge: str = "MLX 4-bit", engine: str = "mlx", sheetsage2: bool = False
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
        estimate=ESTIMATE if badge == "MLX 4-bit" else None,
        engine=engine,
        streaming=True,
        retake=True,
        loop_depths=(1, 2, 3),
        default_loop_depth=2,
        score_tools=True,
        prompt_examples=True,
    )
