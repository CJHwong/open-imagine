"""What YuE2 offers when it runs on a CUDA GPU.

The modes, limits and settings are the model's, so they come from the same record at every
build. What differs between the two entries is the precision, and with it the badge, the
memory the child holds and the figure the form shows.
"""

import unicodedata

from studio.l1_entities.music_capabilities import MusicCapabilities, MusicEstimate

MAX_LYRICS_CHARACTERS = 2500
"""How much lyric this engine finishes in one song, for a text in an alphabet.

The engine writes at most 4,096 tokens of score and 9,000 of singing, its own defaults, and
a song that reaches either end is kept without its ending. Measured on the DGX Spark on
2026-12-29, bf16, with whole songs of verses and choruses, none of which reached an end:

    characters     song              score         singing
    2,636          304.2, 301.7 s    3,179, 3,546  7,605, 7,542
    1,582          186.0 s           2,198         4,650
    1,193          239.1, 203.1 s    2,806, 2,298  5,978, 5,078
    804, Chinese   270.0, 235.9 s    2,178, 2,150  6,750, 5,898
    359, Chinese   159.0 s           1,449         3,975

A speech recognizer heard every verse and bridge line of the four longest. The limit is the
longest finished song minus a margin, and the score is the budget it comes closest to. One
line repeated to fill the length takes more singing per character than a song does, so it
can still lose its ending.
"""

MAX_DENSE_CHARACTERS = 800
"""The same limit for Chinese, where one character is a whole syllable. Japanese and Korean
are held to it too, unmeasured, because they also write a syllable per character."""


def lyric_load(lyrics: str) -> float:
    """What a lyric costs, counted in alphabet characters, so a mixed text adds up."""
    dense = sum(unicodedata.east_asian_width(character) in "WF" for character in lyrics)
    return len(lyrics) - dense + dense * MAX_LYRICS_CHARACTERS / MAX_DENSE_CHARACTERS


# The measured cost on the NVFP4 build, DGX Spark GB10, seed 7, one operation at a time
# through the studio API on 2026-11-15. Warm runs, after the first case paid the load.
# Characters of the lyric, and the wall time:
#
#   33  67.2    272  89.2    413  98.2    483  164.5
#
# A line through those four gives 52.4 s plus 0.175 s per lyric character. It reads 58.2,
# 100.0, 124.6 and 136.9 s, so the worst error is 28 s on a run of 165 s.
#
# That is a wide scatter, and it is the engine's, not the fit's. The time follows the song
# the engine chooses, and that choice is not the lyric length: the 33-character line sang
# 209 s of audio in 67.2 s, and a 60-character Mandarin lyric sang 69 s in 31.1 s.
# `MusicEstimate` reads one line in lyric characters, so this is the shape it can hold, and
# a figure this engine returns can be half or double a short run.
#
# Plan, transcribe and cover run whole stages rather than a song, so they carry one figure
# each. Plan took 9.0 s. Transcribe took 25.7 s and cover 45.5 s on a 20 s reference, both
# warm. The first cover of a fresh studio took 52.1 s, which carries the pinned
# transcriber's install.
#
# An instrumental took 126.8 s warm and 126.1 s on its first run, so this path carries no
# load worth naming. Against the 53.6 s that the line reads for its seven characters, the
# melody it transfers costs 73.2 s.
NVFP4_ESTIMATE = MusicEstimate(
    generate_base_seconds=52.4,
    generate_seconds_per_lyric_character=0.175,
    instrumental_extra_seconds=73.2,
    plan_seconds=9.0,
    cover_seconds=45.5,
    transcribe_seconds=25.7,
)

# The same sweep on the bf16 build, 2026-11-15, warm runs, and four longer songs from
# 2026-12-29:
#
#   33  117.2    272  137.3    413  318.8    535  202.6
#   776  183     1193  307     1193  236     1582  217
#
# A line through those eight gives 167.4 s plus 0.063 s per lyric character. It reads 169.5,
# 184.5, 193.4, 201.1, 216.3, 242.6, 242.6 and 267.1 s, so the worst error is 125 s, on the
# 413-character run. The first four alone gave 0.272 s per character, which reads 539 s for
# the 1,582-character song that took 217 s.
#
# That scatter is the engine's, and it is wider here than on the pack. The wall time
# follows the song the engine writes, and the songs differ in length: the 413-character
# run sang 444 s of audio in 318.8 s and the 535-character run sang 272 s in 202.6 s. Per
# second of audio the bf16 build takes 0.67 to 0.86 s against the pack's 0.32 to 0.48.
#
# Plan took 17.0 s, cover 126.3 s and transcribe 21.1 s on the same 20 s reference. An
# instrumental took 250.8 s against the 167.8 s that the line reads for its seven characters,
# so the melody costs 83.0 s.
BF16_ESTIMATE = MusicEstimate(
    generate_base_seconds=167.4,
    generate_seconds_per_lyric_character=0.063,
    instrumental_extra_seconds=83.0,
    plan_seconds=17.0,
    cover_seconds=126.3,
    transcribe_seconds=21.1,
)

ESTIMATES = {"bf16": BF16_ESTIMATE, "nvfp4": NVFP4_ESTIMATE}


# backend id -> what sets the entry apart in the picker, which shows no badge.
DESCRIPTIONS = {
    "yue_2": "Full songs with an editable score of melody and chords, and covers.",
    "yue_2_nvfp4": "YuE2 with 4-bit lyric stages, about three times faster than bf16, with the same score editing and covers.",
}


def yue2_cuda_capabilities(backend_id: str = "yue_2", name: str = "YuE2", badge: str = "bf16"):
    """The record for one entry. `badge` is the build the child was started with, so a
    section that overrides it shows the figure measured on that build. The fp8 build has no
    sweep of its own, and it measured within 9% of bf16 per second of audio, so it reads the
    bf16 figure."""
    return MusicCapabilities(
        backend_id,
        name,
        badge,
        description=DESCRIPTIONS.get(backend_id, DESCRIPTIONS["yue_2"]),
        # The form counts and refuses by these two, as `lyric_load` does. The shared record's
        # 20000 is the model's own figure, not this engine's.
        max_lyrics_characters=MAX_LYRICS_CHARACTERS,
        max_dense_lyrics_characters=MAX_DENSE_CHARACTERS,
        estimate=ESTIMATES.get(badge, BF16_ESTIMATE),
        engine="cuda",
    )
