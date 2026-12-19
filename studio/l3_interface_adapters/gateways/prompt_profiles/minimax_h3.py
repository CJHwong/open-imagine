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

Extend is the studio's own mode, and the skill does not name it. The engine carries the tail of
the source clip and its sound into the run as clean history, with no label, and the run is on
the base transformer. So the mode reads base-en, and its brief says what the guide cannot. It is
not Ref2VA's `video continuation`, which names the source `<Video 1>` and runs on the reference
transformer.
"""

from studio.l1_entities.prompt_profile import FileLabel, ProfileMode, PromptProfile
from studio.l3_interface_adapters.gateways.prompt_profiles.pinned_skill import PinnedSkill

REVISION = "199b7d0e1fd95e7b3eafa8c15eca692534142427"
SKILL = "SKILL.md"
BASE = "references/base-en.txt"
REF = "references/ref-en.txt"

EXTEND_BRIEF = (
    "This mode is Extend, which the guide does not name. The target model receives the last "
    "frames and the sound of a source clip, and it generates only the part after them. Write the "
    "prompt of that new part in the structure the guide gives for a text prompt. [Shot 1] "
    "continues from the last moment of the source, in the same framing, place, light and sound. "
    "Do not describe the source from its start. Time 00:00.000 is the first new frame, and the "
    "duration is the length of the new part. The source has no label. An attached picture is the "
    "ending frame on the last new frame: end the action on it, and give it no `<Picture N>` label."
)

# The guide lets a picture be a frame of the target video. The studio sends a picture of this
# mode as a reference, and a caller that sends a keyframe says so in the plan or the request. Without this
# brief, Gemma 4 26B wrote `keyframe completion` for one reference picture in 30 of 30 answers.
REF_BRIEF = (
    "Each picture of this mode is a reference, so its task type is `reference generation`. Do not "
    "choose `keyframe completion` for it. The one exception is a picture that the text below "
    "names as the first frame, the last frame or a keyframe of the target video. A picture is "
    "never a source video, so it never makes a `video continuation`."
)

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
            reference_brief=REF_BRIEF,
        ),
        ProfileMode(
            "extend",
            "continue a source clip with audio",
            (SKILL, BASE),
            images="the ending frame on the last new frame of the extended clip",
            max_images=1,
            unattached_labels=(FileLabel("Audio"), FileLabel("Video")),
            brief=EXTEND_BRIEF,
            picture_labels=False,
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
