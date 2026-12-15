"""MiniMax's official h3-prompt-writing skill as the H3 Prompt Profile.

The skill ships in MiniMax-AI/MiniMax-H3 under the MiniMax H3 Community License, so the
studio does not copy it into this repository. It fetches the pinned revision once, checks
every file against the digest below, and keeps it in the user's cache.

At revision 199b7d0e the skill holds SKILL.md, references/base-en.txt and
references/ref-en.txt (and agents/openai.yaml, UI metadata for one agent host, which carries
no prompting rule). The skill's own workflow picks the reference by input mode: base-en for
T2VA, I2VA, FL2VA and L2VA, ref-en for Ref2VA. Each mode here reads SKILL.md and that one
reference, which is everything the skill tells an agent to read for the mode. Reading both
references for every request would add about 6,000 tokens of rules for another mode.
"""

from studio.l1_entities.prompt_profile import FileLabel, ProfileMode, PromptProfile
from studio.l3_interface_adapters.gateways.prompt_profiles.pinned_skill import PinnedSkill

REVISION = "199b7d0e1fd95e7b3eafa8c15eca692534142427"
SKILL = "SKILL.md"
BASE = "references/base-en.txt"
REF = "references/ref-en.txt"

PROFILE = PromptProfile(
    id="minimax_h3",
    name="MiniMax H3 prompt writing",
    target_models=("minimax_h3", "minimax_h3_flash"),
    modes=(
        ProfileMode("t2va", "text to video with audio", (SKILL, BASE)),
        ProfileMode(
            "i2va",
            "first frame to video with audio",
            (SKILL, BASE),
            images="the first frame",
            max_images=1,
            min_images=1,
        ),
        ProfileMode(
            "fl2va",
            "first and last frame to video with audio",
            (SKILL, BASE),
            images="a keyframe: <Picture 1> is the first frame and <Picture 2> is the last frame",
            max_images=2,
            min_images=2,
        ),
        ProfileMode(
            "l2va", "last frame to video with audio", (SKILL, BASE), images="the last frame", max_images=1, min_images=1
        ),
        ProfileMode(
            "ref2va",
            "full-reference video with audio",
            (SKILL, REF),
            images="a reference picture of a subject, a place or a style",
            max_images=9,
            min_images=1,
            # The task types of ref-en.txt, section 3, that need an audio or a video file.
            unattached_labels=(
                FileLabel("Audio", ("audio reuse", "audio reference")),
                FileLabel("Video", ("video editing", "video continuation")),
            ),
        ),
    ),
    default_mode="t2va",
    image_mode="ref2va",
    source=f"github.com/MiniMax-AI/MiniMax-H3@{REVISION[:8]}/skills/h3-prompt-writing",
)

SKILL_PROFILE = PinnedSkill(
    profile=PROFILE,
    base_url=f"https://raw.githubusercontent.com/MiniMax-AI/MiniMax-H3/{REVISION}/skills/h3-prompt-writing/",
    revision=REVISION,
    digests={
        SKILL: "a7000443588ca3f145e3b3fd8900f14e0325dc460bd811268fac89a9dc8e56d0",
        BASE: "2cfebc096a6e08370f288d468d90b60f7f9bcb938f94bf090816e910e48e75fc",
        REF: "1e574f356716ad55612247ffb7bbccbcdb484ad96599d63c7dca1af186b1fab7",
    },
)
