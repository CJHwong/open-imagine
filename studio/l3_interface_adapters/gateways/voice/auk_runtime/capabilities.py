"""AuK modes and templates.

Edit templates retain their measured instructions. Design templates adapt the
upstream cookbook and demo descriptions. They expose separate voice attributes.
"""

from dataclasses import replace

from studio.l1_entities.voice_capabilities import (
    Capabilities,
    Choice,
    Estimate,
    LoadingPolicy,
    ModeSpec,
    ParamSpec,
    Template,
)
from studio.l3_interface_adapters.gateways.template_translations import translate_templates
from studio.l3_interface_adapters.gateways.voice.auk_runtime.chunks import AUK_SPEECH_RATE
from studio.l3_interface_adapters.gateways.voice.auk_runtime.template_translations import TRANSLATIONS

SECONDS = ParamSpec(
    id="seconds",
    kind="number",
    default=0,
    minimum=0,
    maximum=120,
    step=0.5,
)
"""The length of the clip. 0 lets the adapter choose: from the text for clone and
design, from the input for edit. The model does not choose a length itself."""

CONVERT = ParamSpec(
    id="convert",
    kind="choice",
    default="tw2s",
    choices=(Choice("tw2s", "Traditional to Simplified"), Choice("off", "As written")),
)
"""Traditional Chinese is mispronounced as written: 颱風假 came back as 肥豐假. With
opencc tw2s first it read 6 of 6 hard words. tw2s changes characters only, so
Taiwan vocabulary survives."""

VOICE = ParamSpec(
    id="voice",
    kind="text",
    default="",
    hint="Describe the voice in detail: age, gender, tone, pace, volume, accent. "
    "Example: A woman in her thirties reading the evening news, calm, clear and warm, "
    "at a steady pace and medium volume, with a neutral American accent.",
)
"""The voice to build, in words, for design. Chinese or English. A one-line
description was read aloud in 3 of 3 seeds; a detailed one in 0 of 3."""


def _choice(id: str, default: str, *values: str) -> ParamSpec:
    return ParamSpec(id=id, kind="choice", default=default, choices=tuple(Choice(value, value) for value in values))


def _words(id: str, hint: str = "", default: str = "") -> ParamSpec:
    return ParamSpec(id=id, kind="text", default=default, hint=hint)


# Sources: Tencent-Hunyuan/AuK, commit 9481474f107ee4d8dec959b3aed05b0627cebbf8,
# docs/COOKBOOK.md section 1.2 and src/auk/infer/infer_gradio.py lines 25-45.
DESIGN_TEMPLATES = (
    Template(
        "Voice profile",
        "Define the speaker, texture, pace and delivery",
        "A {speaker} speaks with a {texture} voice. Use a {pace} pace and {delivery} delivery.",
        "Design",
        (
            _words("speaker", default="narrator"),
            _words("texture", default="warm and clear"),
            _words("pace", default="steady, moderate"),
            _words("delivery", default="natural, calm and precise"),
        ),
        target="voice",
    ),
    Template(
        "Conversation",
        "Describe the speaker, listener, setting and emotion",
        "A {speaker} addresses {listener} during {context}. The voice conveys {emotion}, "
        "with natural conversational pauses and clear, expressive phrasing.",
        "Design",
        (
            _words("speaker", default="friendly speaker"),
            _words("listener", default="a close friend"),
            _words("context", default="a quiet conversation at home"),
            _words("emotion", default="warmth and gentle concern"),
        ),
        target="voice",
    ),
    Template(
        "Narration",
        "Set the narrator, subject, pace and tone",
        "A {speaker} narrates {subject}. Use a {pace} pace and a {tone} tone, "
        "with clear diction, balanced volume and deliberate phrase endings.",
        "Design",
        (
            _words("speaker", default="documentary narrator"),
            _words("subject", default="an everyday discovery"),
            _words("pace", default="measured, unhurried"),
            _words("tone", default="warm and thoughtful"),
        ),
        target="voice",
    ),
    Template(
        "Commanding delivery",
        "Choose the speaker, audience, pace and emphasis",
        "A {speaker} addresses {audience} with confidence and clear projection. "
        "Use a {pace} pace, {emphasis}, and firm, controlled phrase endings.",
        "Design",
        (
            _words("speaker", default="confident leader"),
            _words("audience", default="a small team"),
            _words("pace", default="deliberate, varied"),
            _words("emphasis", default="strong emphasis on key words"),
        ),
        target="voice",
    ),
    Template(
        "Dramatic character",
        "Build a character, scene, texture and emotional shift",
        "A {character} speaks during {scene}. The voice has a {texture} texture. "
        "Convey {emotion}, with deliberate pauses, precise diction and expressive changes in intensity.",
        "Design",
        (
            _words("character", default="theatrical storyteller"),
            _words("scene", default="a surprising revelation"),
            _words("texture", default="rich and resonant"),
            _words("emotion", default="quiet confidence that grows into excitement"),
        ),
        target="voice",
    ),
    Template(
        "Emotional delivery",
        "Shape the speaker, emotion, pace and delivery",
        "A {speaker} expresses {emotion}. Use a {pace} pace and {delivery} delivery. "
        "Let the emotion shape the breath, pauses and phrase endings while keeping the words clear.",
        "Design",
        (
            _words("speaker", default="reflective speaker"),
            _words("emotion", default="restrained sadness"),
            _words("pace", default="slow, measured"),
            _words("delivery", default="soft, slightly trembling"),
        ),
        target="voice",
    ),
)


EDIT_TEMPLATES = (
    Template(
        "Replace words",
        "Change a word or phrase in the recording",
        "Replace '{original}' with '{new}'.",
        "Words",
        (_words("original"), _words("new")),
    ),
    Template(
        "Insert words",
        "Add words before a phrase",
        "Add '{text}' before '{anchor}'.",
        "Words",
        (_words("text"), _words("anchor")),
    ),
    Template(
        "Remove words",
        "Cut a phrase out. Check the words around the cut.",
        "Remove '{text}'.",
        "Words",
        (_words("text"),),
    ),
    Template(
        "Pitch",
        "Higher by 1 to 3 semitones",
        "Raise the pitch by {semitones} semitones.",
        "Sound",
        (ParamSpec(id="semitones", kind="number", default=2, minimum=1, maximum=3, integer=True, step=1),),
    ),
    Template(
        "Speed",
        "Slower or faster. The length changes with it.",
        "Adjust the speech speed to {speed}x.",
        "Sound",
        (_choice("speed", "1.5", "0.5", "0.75", "1.25", "1.5", "2.0"),),
        length_by="speed",
    ),
    Template(
        "Volume",
        "Louder by 5, 10 or 15 dB. It helps quiet audio most.",
        "Increase the volume by {decibels} dB.",
        "Sound",
        (_choice("decibels", "10", "5", "10", "15"),),
    ),
    Template(
        "Emotion",
        "Change how it is said, not what",
        "Change the emotion to {emotion}.",
        "Voice",
        (_choice("emotion", "calm", "happy", "angry", "sad", "fearful", "surprised", "disgusted", "calm", "excited"),),
    ),
    Template(
        "Timbre",
        "A voice described in words, keeping the content",
        'Keep the spoken content unchanged and change the timbre to: "{description}".',
        "Voice",
        (_words("description", "for example: a deep, gravelly older man"),),
    ),
    Template(
        "To whisper",
        "Soft speech, same speaker",
        "Convert this speech into a soft whisper while preserving the speaker and content.",
        "Voice",
    ),
    Template(
        "From whisper",
        "Normal speech, same speaker",
        "Convert this whispered speech into a normal speaking voice while preserving the speaker and content.",
        "Voice",
    ),
    Template(
        "Remove accent",
        "Keep the voice and the words",
        "Remove the regional accent while preserving the speaker's voice and content.",
        "Voice",
    ),
    Template(
        "Remove sounds",
        "Breaths, laughs, coughs or humming",
        "Remove all {sounds} from the audio.",
        "Voice",
        (_choice("sounds", "breaths", "breaths", "laughs", "coughs", "humming"),),
    ),
    Template(
        "Add a sound",
        "A laugh, cough or sigh at the start or end",
        "Add a {sound} at the {position} of the speech.",
        "Voice",
        (_choice("sound", "laugh", "laugh", "cough", "sigh"), _choice("position", "beginning", "beginning", "end")),
    ),
    Template(
        "Denoise",
        "Take out background noise, keep the rest",
        "Remove only the background noise, preserve everything else, and output audio of the same length.",
        "Clean-up",
    ),
    Template(
        "Dereverberate",
        "Take out room echo, keep the rest",
        "Remove only the room reverberation, preserve everything else, and output audio of the same length.",
        "Clean-up",
    ),
    Template(
        "Enhance",
        "Noise and echo together. The best choice for a poor recording.",
        "Preserve all speakers, remove noise and reverberation, and output clean speech of the same length.",
        "Clean-up",
    ),
    Template(
        "Fix muffled or clipped audio",
        "Repair a muffled or clipped recording",
        "Repair the {defect} and restore natural, clear speech.",
        "Clean-up",
        (_choice("defect", "muffling", "muffling", "clipping"),),
    ),
    Template(
        "Keep one speaker",
        "Name words that speaker says in the clip",
        'Keep only the speaker who says "{content}" and remove all other speakers.',
        "Clean-up",
        (_words("content", "words that speaker says in the clip"),),
    ),
    Template(
        "Voices only",
        "Keep speech and singing, drop the music",
        "Keep all human voices, including speech and singing, and remove everything else.",
        "Clean-up",
    ),
    Template(
        "Vocals only",
        "Keep the singing, drop the band",
        "Keep only the singing voice and remove everything else.",
        "Clean-up",
    ),
    # The other direction of the same task, measured on a made mix of speech and three steady tones:
    # this wording returned the tones alone, with none of the speech's energy above 400 Hz and the
    # tones' own level. An instruction that said "keep only the instrumental music" kept the voice and
    # only made it quieter, so the wording is the whole of it.
    Template(
        "Music only",
        "Keep the band, drop the voices",
        "Remove the singing and speaking voice and keep everything else.",
        "Clean-up",
    ),
)


DESIGN_TEMPLATES = translate_templates(DESIGN_TEMPLATES, TRANSLATIONS, locale="zh-TW")
EDIT_TEMPLATES = translate_templates(EDIT_TEMPLATES, TRANSLATIONS, locale="zh-TW")


def _modes(
    estimate: Estimate,
    design_estimate: Estimate | None = None,
    call_seconds: ParamSpec = SECONDS,
    clone_estimate: Estimate | None = None,
) -> tuple[ModeSpec, ...]:
    # The text-only mode leads, as Generate does on Drama-3: the form opens on it. Design and
    # Clone fit their speech into a length computed from the script when `seconds` is 0, so
    # their estimates carry the rates of that length. Edit keeps the reference's length. The
    # length is the engine's own rule. The time per audio second of an automatic run was
    # measured for Flash only (docs/reference/measured-memory-and-time.md, 2026-12-12); Base
    # applies its fixed-length constants to it.
    design_estimate = replace(design_estimate or estimate, speech_rate=AUK_SPEECH_RATE)
    clone_estimate = replace(clone_estimate or estimate, speech_rate=AUK_SPEECH_RATE)
    return (
        ModeSpec(
            id="design",
            label="Design",
            params=(VOICE, SECONDS, CONVERT),
            text_hint="What the voice should say. Describe the voice in Voice description.",
            text_required="Write what the voice should say.",
            templates=DESIGN_TEMPLATES,
            estimate=design_estimate,
        ),
        ModeSpec(
            id="clone",
            label="Clone",
            params=(call_seconds, CONVERT),
            text_hint="What the voice in the reference clip should say.",
            text_required="Write what the voice should say.",
            min_references=1,
            max_references=1,
            estimate=clone_estimate,
        ),
        ModeSpec(
            id="edit",
            label="Edit",
            params=(call_seconds, CONVERT),
            text_hint="What to change in the clip, as an instruction.",
            text_required="Write what to change.",
            templates=EDIT_TEMPLATES,
            min_references=1,
            max_references=1,
            estimate=estimate,
        ),
    )


def auk_capabilities(variant: str) -> Capabilities:
    """`variant` is "flash", 4 steps, or "base", 32 steps. They load different weights."""
    # Measured on an M1 Pro, 32 GB, 8-bit, one run each, the engine already loaded:
    #   flash  clone 24s in 23.2s (0.97), edits 11.6s in 14 to 27s (1.2 to 2.3)
    #   base   clone 24s in 115.9s (4.83), edit 24s in 164.0s (6.83)
    # Loading is paid once, when the child starts: 53s cold, 4s with the weights cached.
    rtf, overhead = (1.3, 2.0) if variant == "flash" else (5.5, 2.0)
    estimate = Estimate(rtf=rtf, overhead=overhead)
    return Capabilities(
        loading=LoadingPolicy(
            policy="download_on_prepare",
            repository="smcleod/AuK-MLX-8bit",
            revision="abffd38adf7d9f0a94822e7c153e0c4ef70ef213",
            note="The first Voice run downloads pinned weights if missing. Later runs reuse the cache.",
        ),
        backend_id="auk_flash" if variant == "flash" else "auk_base",
        name="AuK Flash" if variant == "flash" else "AuK",
        badge="int8",
        description=(
            "Tencent's 1.5B speech model distilled to four steps: voice design, cloning and recording edits for quick takes."
            if variant == "flash"
            else "The base AuK at its full 32-step recipe: voice design, cloning and recording edits, slower than Flash."
        ),
        max_batch=16,
        default_mode="design",
        # Office M5 Pro, warm, 8-bit. See the 2026-12-12 automatic-length rows.
        modes=_modes(
            estimate,
            design_estimate=Estimate(rtf=0.281, overhead=1.87),
            clone_estimate=Estimate(rtf=0.289, overhead=0.28),
        )
        if variant == "flash"
        else _modes(estimate),
    )


def auk_cuda_capabilities(variant: str = "flash") -> Capabilities:
    """AuK on an NVIDIA GPU, measured on a DGX Spark, GB10, bf16, 2026-11-28.

    Flash, through the API, warm: design 4s in 3.3s, and clone and edit 3s in 1.4 and 1.3s.
    Direct engine calls, warm: design 4s in 1.6s, 7s in 1.3s and 12s in 1.9s; clone 4s in
    1.9s and 12s in 3.2s. The first audio call of a process adds about 7s. Loading takes
    9.8s; the model held 21.4 GiB idle and a 4s run peaked at 25.3 GiB. The Edit estimate
    allows rtf 0.3 and 2s overhead, which covers the API figures with room.

    Base, through the API, warm: design 4s of audio in 28.5s, and clone and edit 4s in 12.0
    and 11.6s. The first design of a process took 55.5s with the load; the load alone took
    12.7s. The model held 29.4 GiB and the cold run moved the machine by 29.45 GiB. Design
    spends one extra call on its voice sample, so its estimate uses a higher rate: 6.5
    against 2.5.

    From 2026-12-05 the child stores the Linear and Conv1d weights at bf16 on a machine that
    shares memory. A cold 4s design then moved the machine by 27.5 GiB for Flash and 25.9 for
    Base, and each idled at about 16 GiB. The f32 weights still exist during the load, so the
    peak stays above the idle figure. The estimates carry the new pegs.
    """
    if variant == "base":
        return _base_cuda_capabilities()
    estimate = Estimate(rtf=0.3, overhead=2.0)
    return Capabilities(
        loading=LoadingPolicy(
            policy="download_on_prepare",
            repository="tencent/AuK-Flash",
            revision="575b92f0895f75180bf2cbd35f2e176c5732b8ed",
            note="The first Voice run downloads about 18 GB: the release and its Qwen encoder at pinned revisions. Later runs reuse the cache.",
        ),
        backend_id="auk_flash",
        name="AuK Flash",
        badge="bf16",
        description="Tencent's 1.5B speech model distilled to four steps: voice design, cloning and recording edits for quick takes.",
        max_batch=16,
        default_mode="design",
        # Spark, warm, BF16. See the 2026-12-12 automatic-length rows.
        modes=_modes(
            estimate,
            design_estimate=Estimate(rtf=0.184, overhead=0.89),
            clone_estimate=Estimate(rtf=0.179, overhead=0.45),
        ),
        load_seconds=9.8,
        engine="cuda",
    )


BASE_CUDA_LONGEST_REFERENCE_SECONDS = 64.5
"""Measured on the DGX Spark on 2026-12-07, a cold Base clone at a 24.8 s call took 305 s from a
44.5 s reference and 505 s from 64.5 s. From 120 s it passed 74.90 GiB and had not finished in 900
s. Flash made the 64.5 s clone in 34 s and takes references to 120 s."""
BASE_CUDA_CALL_SECONDS = ParamSpec(
    id="seconds",
    kind="number",
    default=0,
    minimum=0,
    maximum=60,
    step=0.5,
    limit_note="AuK on CUDA runs a clone or edit call of at most 60 seconds. "
    "AuK Flash takes calls up to 120 seconds and runs much faster.",
)
"""A requested clone or edit length on Base CUDA. 60 s is the longest call that finished: a cold
clone from a 64.5 s reference took 796 s at 48.05 GiB. An edit at a 120 s call had not finished
after 600 s."""


def _base_cuda_capabilities() -> Capabilities:
    return Capabilities(
        loading=LoadingPolicy(
            policy="download_on_prepare",
            repository="tencent/AuK",
            revision="790742b71a4430120daf2b2099192abae449eb9f",
            note="The first Voice run downloads about 18 GB: the base release and its Qwen encoder at pinned revisions. Later runs reuse the cache.",
        ),
        backend_id="auk_base",
        name="AuK",
        badge="bf16",
        description="The base AuK at its full 32-step recipe: voice design, cloning and recording edits, slower than Flash.",
        max_batch=16,
        default_mode="design",
        modes=_modes(
            Estimate(rtf=2.5, overhead=2.0),
            design_estimate=Estimate(rtf=6.5, overhead=2.0),
            call_seconds=BASE_CUDA_CALL_SECONDS,
        ),
        max_reference_seconds=BASE_CUDA_LONGEST_REFERENCE_SECONDS,
        reference_limit_note="AuK Flash takes references up to 120 seconds and runs much faster.",
        load_seconds=12.7,
        engine="cuda",
    )
