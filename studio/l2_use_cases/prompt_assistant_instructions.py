"""The behaviour rules of Enhance and Refine, apart from any model's prompting guide.

The system text puts the target model's guide first and the operation's rules after it. The
guide is the long, fixed part, so a model that keeps a prefix cache reads it once for both
operations of one mode.
"""

import re

from studio.l1_entities.language_capabilities import ENHANCE
from studio.l1_entities.prompt_assistance import PromptReference, PromptSectionDiff
from studio.l1_entities.prompt_profile import FileLabel, ProfileMode, PromptGuide

# Quoted text in the request. It may be a spoken line or the visible words on a sign, so the
# check asks only that the words survive. It does not decide which of them are spoken.
_QUOTED_LINE = re.compile(r'"([^"\n]+)"')
# A bracketed prefix, such as the task types that open the guide's summary.
_BRACKETS = re.compile(r"\[([^\]\n]*)\]")
# The guide joins task types with " + ". A model may write another separator.
_TASK_TYPE_SEPARATORS = re.compile(r"[+,/;|&]")
# The guide's tag for spoken words.
_DIALOGUE_TAG = re.compile(r"<d>(.*?)</d>", re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"</?d>", re.IGNORECASE)
# An instruction replaces dialogue only when it asks for a replacement of a spoken part. A
# camera or an appearance instruction can also say "replace", and that must not drop the
# protection from an existing line.
_REPLACEMENT_CUES = (
    "replace",
    "rewrite",
    "change",
    "say instead",
    "instead of",
    "改成",
    "換成",
    "改為",
    "換為",
    "取代",
    "替換",
    "刪掉",
    "刪除",
    "変更",
    "置き換え",
    "差し替え",
)
_DIALOGUE_TERMS = (
    "line",
    "dialogue",
    "dialog",
    "speech",
    "spoken",
    "says",
    "say",
    "saying",
    "words",
    "quote",
    "voice",
    "subtitle",
    "台詞",
    "台词",
    "對白",
    "对白",
    "說",
    "说",
    "講",
    "讲",
    "說話",
    "说话",
    "講話",
    "讲话",
    "口白",
    "セリフ",
    "台詞",
    "発話",
)

# The generation workflow, apart from the profile's writing grammar. The value is neutral so
# the writer describes the task without inventing a conditioning rule that the mode lacks.
GENERATION_TASKS = {
    "generate": "generate a new clip.",
    "edit": "edit the source clip. Describe the whole result, not the edit.",
    "extend": "extend the source clip. Describe the whole result, including what follows it.",
    "video_to_audio": "write the sound of the source clip. Do not change its picture.",
    "remake": "remake the source clip from its keyframes.",
}

GUIDE_HEADER = (
    "You are a prompt writer. The guide below is the official prompting guide of the "
    "generation model that will read your prompt. Follow it exactly: its field names, "
    "section order, labels and timing notation."
)

ENHANCE_RULES = """\
TASK: ENHANCE
Write the best prompt for the request, in the structure the guide gives for the mode.
- Keep every fact of the request: subjects, actions, dialogue, visible text and its language.
- Add only concrete detail that serves the request. Do not change its subject.
- Do not add an event, an ending or a new shot that the request does not state. If the clip
  is longer than the action, slow the stated action or hold the shot.
- Write speech only when the request quotes it or asks for it.
- Keep each person and object the request names, and its count.
- An action aimed at another person keeps that person. When someone speaks to, smiles at or
  hands a thing to a person, write that person as the receiver, in frame or at its edge. Do
  not aim the action at the camera or replace it with a different action.
- If pictures are attached, read them. Refer to each by its label as the guide says.
- Output the prompt only. No preamble, no notes, no Markdown code fences."""

_REFINE_CONTENT_RULES = """\
- Change only what the instruction asks for. Keep every other fact, also a fact that an
  earlier revision added, such as an action or its time.
- Write the result, not the revision. Describe what the video shows. Do not write words
  such as "now", "instead of", "changed", "original" or "as before" about the edit.
- If the instruction changes something the prompt already states, replace that statement in
  each place that states it. For example, a camera move replaces "Fixed camera"; do not keep both.
- The parts of the prompt must agree. If a part states the thing that changes, such as a
  summary or a list of shots, revise it too. Do not touch a part that does not state it.
- A change of the picture does not change a sound or music part. A change of the sound
  does not change a picture part.
- A time in the instruction is exact. Write the same value in the guide's notation:
  3 seconds is 00:03.000. Do not move a time that the instruction does not name.
- A cut to another framing starts a new shot. Give it the guide's next shot label, such
  as [Shot 2], with its start time, and revise each list of shots. Do not invent a shot,
  an action or an object that the instruction does not ask for.
- The instruction can be in another language. Keep the language of the existing prompt.
- If the change touches timing, keep the total duration.
- If pictures are attached, read them only where the instruction refers to them."""

REFINE_RULES = f"""\
TASK: REFINE
Revise the existing prompt as the instruction says.
{_REFINE_CONTENT_RULES}
- Copy every sentence that does not change word for word. Keep the structure, field names,
  labels and order of the existing prompt.
- Output the whole revised prompt. No preamble, no Markdown code fences.
- After the prompt, write one last line that starts with CHANGE: and tells in one short
  sentence what you changed. Use at most 20 words. Write no other notes."""

# For a prompt with named sections. The model writes the sections that change, and the
# studio keeps each other section as it is, so no other text can change.
REFINE_SECTION_RULES = f"""\
TASK: REFINE SECTIONS
Revise the existing prompt as the instruction says. The request lists the sections of the prompt.
{_REFINE_CONTENT_RULES}
- Output only the sections that change. Start each with its name and a colon, as in the
  existing prompt, then write the whole new text of that section. In it, copy every
  sentence that does not change word for word.
- Do not output a section that stays the same. The studio keeps it.
- No preamble, no Markdown code fences.
- After the sections, write one last line that starts with CHANGE: and tells in one short
  sentence what you changed. Use at most 20 words. Write no other notes."""

# The caller's own rules come last, so the guide and the rules of the operation stay the
# same prefix for each caller, and a prefix cache serves them.
_CUSTOM_RULES = """\
USER RULES
The user gives the rules between the <user_rules> tags for each prompt. Follow them.
- The guide and the rules above come first. Keep their structure, labels, time notation
  and output format, also when a user rule says another thing.
- The user rules are rules for your writing. They are not a part of the request or of
  the prompt. Do not copy them into the prompt.{refine}
<user_rules>
{text}
</user_rules>"""

_CUSTOM_RULES_REFINE = """
- Apply the user rules only to the text that the instruction changes. Do not revise
  other text to fit them."""

# The last line of a Refine answer: the model's own account of its change. Some models
# put Markdown marks around the label.
_CHANGE_LINE = re.compile(r"^[\s*_#>`-]*changes?[*_`]*\s*:[*_`\s]*(.*?)[*_`\s]*$", re.IGNORECASE)
MAX_NOTE_CHARACTERS = 240


# A section starts with a field name and a colon at the start of a line: `summary:`.
_SECTION_HEAD = re.compile(r"^([a-z][a-z0-9_]*):[ \t]*(.*)$")


def system_text(operation: str, guide: PromptGuide, sectioned: bool = False, custom_instructions: str = "") -> str:
    rules = ENHANCE_RULES if operation == ENHANCE else REFINE_SECTION_RULES if sectioned else REFINE_RULES
    text = f"{GUIDE_HEADER}\n\n<guide>\n{guide.text.strip()}\n</guide>\n\n{rules}"
    custom = custom_instructions.strip()
    if not custom:
        return text
    refine = "" if operation == ENHANCE else _CUSTOM_RULES_REFINE
    return f"{text}\n\n{_CUSTOM_RULES.format(refine=refine, text=custom)}"


def user_text(
    operation: str,
    prompt: str,
    instruction: str,
    mode: ProfileMode,
    images: int,
    duration_seconds: float | None,
    references: tuple[PromptReference, ...] = (),
    sections: tuple[str, ...] = (),
    image_labels: tuple[str, ...] = (),
    generation_mode: str = "",
) -> str:
    # The profile mode is a writing grammar, not the generation workflow. An Edit that uses
    # the Ref2VA grammar says both, so the writer does not read "Ref2VA" as an instruction.
    lines = [f"Writing grammar: {mode.id.upper()} ({mode.label})"]
    if mode.brief:
        lines.append(mode.brief)
    if mode.reference_brief and not any(reference.kind == "keyframe" for reference in references):
        lines.append(mode.reference_brief)
    if generation_mode:
        lines.append(f"Generation task: {GENERATION_TASKS[generation_mode]}")
    if duration_seconds is not None:
        lines.append(f"Duration: {duration_seconds:g} seconds")
    attached = list(image_labels)
    if images and not attached:
        # The old contract: the caller sends its images in the plan's picture order, and a
        # request without a plan numbers them from 1. An explicit image_labels list is the
        # only way to name a reordered or partly attached picture.
        attached = [one.label for one in references if one.kind == "picture"][:images]
        if not attached:
            attached = [f"<Picture {index}>" for index in range(1, images + 1)]
    received = set(attached)
    unseen = [reference for reference in references if reference.label not in received]
    if not mode.picture_labels:
        # Said with no picture too: a model that reads the guide's keyframe modes opens its answer
        # with a sentence about <Picture 1>. Gemma 3 12B did so in two of three runs without it.
        seen = (
            f"Attached pictures: {images}. In this mode a picture is {mode.images}. Read it to match what "
            "the prompt describes. "
            if images
            else ""
        )
        lines.append(
            f"{seen}The target model receives no picture as a file. Write no <Picture N> label and no "
            "sentence about a reference frame."
        )
    elif images:
        lines.append(f"Attached pictures, in order: {', '.join(attached)}. In this mode a picture is {mode.images}.")
    elif mode.takes_images:
        lines.append(
            f"No pictures are attached. In this mode a picture is {mode.images}. "
            "Keep each picture label, subject label and subject description of the prompt as it is."
        )
    if unseen:
        described = ", ".join(f"{reference.label} ({reference.kind})" for reference in unseen)
        lines.append(
            f"These references are in the plan, and you did not receive their media: {described}. "
            "Refer to each by its label; do not describe its contents."
        )
        if images:
            lines.append("Describe only the attached pictures.")
        else:
            lines.append("You received no picture, video or audio media. Describe none of them.")
    if mode.unattached_labels:
        names = tuple(label.name for label in mode.unattached_labels)
        lines.append(_unattached_note(names, allowed_labels(names, prompt, instruction, references)))
    if sections:
        lines.append(f"Sections of the existing prompt, in order: {', '.join(sections)}.")
    if operation == ENHANCE:
        lines += ["", "Request:", prompt.strip()]
    else:
        lines += ["", "Existing prompt:", prompt.strip(), "", "Instruction:", instruction.strip()]
    return "\n".join(lines)


def _fold(text: str) -> str:
    return " ".join(text.split())


def quoted_lines(*texts: str) -> tuple[str, ...]:
    """The distinct texts inside double quotes, in the order the request gives them.

    The task defines a quoted text as anything inside double quotes. It does not decide
    whether the text is spoken: a sign's words are quoted too. Whitespace is folded to
    single spaces, so a line that wraps in the request still matches the reply.
    """
    lines: list[str] = []
    for text in texts:
        for match in _QUOTED_LINE.finditer(text):
            line = _fold(match.group(1))
            if line and line not in lines:
                lines.append(line)
    return tuple(lines)


def tagged_lines(prompt: str) -> tuple[str, ...]:
    """The distinct texts inside the prompt's `<d>` tags, in order.

    A Refine request protects these unless its instruction asks for a replacement. The tag
    may hold a language note beside the words, and the whole content is the protected text.
    """
    lines: list[str] = []
    for match in _DIALOGUE_TAG.findall(prompt):
        line = _fold(match)
        if line and line not in lines:
            lines.append(line)
    return tuple(lines)


def asks_for_replacement(instruction: str) -> bool:
    """Whether the instruction asks to replace an existing line, so the old line may go.

    A replacement cue alone is not enough. "Replace the camera movement" is an instruction
    about the picture, and the dialogue must stay. The instruction must also name a spoken
    part, such as a line or the speech, so a camera or an appearance change never drops the
    protection from an existing `<d>` line.
    """
    folded = instruction.casefold()
    return any(cue in folded for cue in _REPLACEMENT_CUES) and any(term in folded for term in _DIALOGUE_TERMS)


def missing_text(answer: str, lines: tuple[str, ...]) -> tuple[str, ...]:
    """The protected texts that do not appear anywhere in the answer.

    Presence is the check, not a `<d>` tag. A quoted sign must stay a sign; requiring a
    tag would make the model speak it. The match is case-sensitive: the guide asks for
    the words verbatim, and a translation or a recased line is not the request's text.
    """
    folded = _fold(answer)
    return tuple(line for line in lines if line not in folded)


def malformed_dialogue_tags(answer: str) -> bool:
    """True when the `<d>` tags are not one open before each close, in order.

    This refuses a closing tag before its opening tag, an unclosed tag, and a tag inside a
    tag. A model can write `[/d]`, as Gemma 4 E4B did on the Mac, and the words still
    appear, so the presence check cannot see it. The order can.
    """
    depth = 0
    for match in _TAG.finditer(answer):
        if match.group(0).startswith("</"):
            if depth == 0:
                return True
            depth -= 1
        else:
            if depth != 0:
                return True
            depth += 1
    return depth != 0


def malformed_warning() -> str:
    """One sentence for an answer that still has a mismatched `<d>` tag after one retry."""
    return "The model wrote a mismatched <d> tag. The prompt was kept as written."


def missing_text_warning(missing: tuple[str, ...]) -> str:
    """One sentence that names every protected text the model dropped or rewrote."""
    lines = "; ".join(f'"{line}"' for line in missing)
    return f"The model did not keep the quoted text verbatim: {lines}. The prompt was kept as written."


def checked_labels(mode: ProfileMode) -> tuple[FileLabel, ...]:
    """The labels an answer may hold only when the request or the plan names them.

    A mode whose pictures take no label adds `<Picture N>` to the labels of its unattached
    files: the target model gets no such file, so the label would point at nothing.
    """
    return mode.unattached_labels if mode.picture_labels else (*mode.unattached_labels, FileLabel("Picture"))


def _label_pattern(names: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(rf"<(?:{'|'.join(re.escape(name) for name in names)}) \d+>")


def _unattached_note(names: tuple[str, ...], named: tuple[str, ...]) -> str:
    """One line that says which file labels the answer may hold.

    A request carries pictures only, and a plan can name a file it does not carry. Without this line a model reads the guide's audio
    examples and writes `<Audio 1>` for plain dialogue, and the summary then claims a reuse
    of a file that does not exist.
    """
    kinds = " or ".join(name.lower() for name in names)
    forms = " or ".join(f"<{name} N>" for name in names)
    if named:
        return f"The request names {', '.join(named)}. Write no other {forms} label."
    return (
        f"No {kinds} file is attached, and the text below names none. Do not write a {forms} label. "
        "Do not choose a task type or a relationship that needs such a file. "
        "Describe every sound as new sound that the target model generates."
    )


def allowed_labels(
    names: tuple[str, ...], prompt: str, instruction: str, references: tuple[PromptReference, ...]
) -> tuple[str, ...]:
    """The file labels an answer may hold: the ones the request text names and the plan's own."""
    return named_labels(names, prompt, instruction, *(reference.label for reference in references))


def named_labels(names: tuple[str, ...], *texts: str) -> tuple[str, ...]:
    """The distinct labels of the given names in the texts, such as `<Audio 1>`, in order."""
    if not names:
        return ()
    pattern = _label_pattern(names)
    labels: list[str] = []
    for text in texts:
        for label in pattern.findall(text):
            if label not in labels:
                labels.append(label)
    return tuple(labels)


def stray_labels(answer: str, labels: tuple[FileLabel, ...], named: tuple[str, ...]) -> tuple[str, ...]:
    """The file labels and task types in the answer that the request gives no file for.

    A label is stray when the request did not name it. A task type is stray when the request
    names no label of its kind: a model can claim `audio reuse` in the summary and write no
    `<Audio N>` at all. Only a whole item of a bracketed prefix counts, in any letter case, so
    prose about sound stays free, and so does a bracket such as `[Shot 1: video editing suite]`.
    """
    stray = [label for label in named_labels(tuple(label.name for label in labels), answer) if label not in named]
    claimed = {
        _fold(item).casefold() for bracket in _BRACKETS.findall(answer) for item in _TASK_TYPE_SEPARATORS.split(bracket)
    }
    for label in labels:
        if any(one.startswith(f"<{label.name} ") for one in named):
            continue
        for task_type in label.task_types:
            if _fold(task_type).casefold() in claimed:
                stray.append(task_type)
    return tuple(stray)


def stray_label_warning(stray: tuple[str, ...]) -> str:
    """One sentence that names each label and task type the model wrote without a file behind it."""
    return (
        f"The model wrote {', '.join(stray)}, but the request names no such file. Remove it before you use the prompt."
    )


def clean_answer(text: str) -> str:
    """The prompt without a reasoning block or a code fence the model added anyway."""
    answer = text.strip()
    # Only a block that opens the answer is reasoning. A "</think>" inside the prompt, such as
    # quoted sign text, is the prompt's own and stays.
    if answer.startswith("<think>") and "</think>" in answer:
        answer = answer.split("</think>", 1)[1].strip()
    if answer.startswith("```") and answer.endswith("```"):
        answer = answer[3:-3]
        first, _, rest = answer.partition("\n")
        # The fence's language tag, such as ```text, is not part of the prompt.
        answer = rest if first.strip().isalnum() or not first.strip() else answer
    return answer.strip()


def split_change_note(answer: str) -> tuple[str, str]:
    """The prompt and the note of a Refine answer. The note is empty when the model wrote none.

    Only the last line can be the note, so a line of the prompt that starts with the same
    word stays in the prompt."""
    body, _, last = answer.strip().rpartition("\n")
    found = _CHANGE_LINE.match(last)
    if found is None:
        return answer.strip(), ""
    note = " ".join(found.group(1).split())
    if len(note) > MAX_NOTE_CHARACTERS:
        note = note[: MAX_NOTE_CHARACTERS - 1].rstrip() + "…"
    return body.strip(), note


def section_names(prompt: str) -> tuple[str, ...]:
    """The names of the sections of a prompt, in order. Empty when the prompt has fewer
    than two, or a name two times: such a prompt is revised as a whole."""
    names = tuple(found.group(1) for line in prompt.split("\n") if (found := _SECTION_HEAD.match(line)))
    return names if len(names) >= 2 and len(set(names)) == len(names) else ()


def _sections(text: str, names: tuple[str, ...]) -> tuple[list[str], dict[str, list[str]]]:
    """The lines before the first section, and the lines of each section with its head line.
    Only a name of `names` starts a section, so a line of a section that looks like a head stays in it."""
    before: list[str] = []
    found: dict[str, list[str]] = {}
    current = before
    for line in text.split("\n"):
        head = _SECTION_HEAD.match(line)
        if head and head.group(1) in names and head.group(1) not in found:
            current = found[head.group(1)] = []
        current.append(line)
    return before, found


def merge_sections(prompt: str, answer: str) -> tuple[str, tuple[str, ...]]:
    """The prompt with the sections of the answer in place of its own, and their names.

    Each section that the answer does not hold stays as it is, character for character.
    A new section keeps the layout of the old one: its text on the head line or below it,
    and the empty lines after it."""
    names = section_names(prompt)
    before, old = _sections(prompt, names)
    _, new = _sections(answer, names)
    changed = []
    lines = list(before)
    for name in names:
        kept = old[name]
        if name in new:
            text = "\n".join(new[name]).split(":", 1)[1].strip()
            inline = bool(kept[0].split(":", 1)[1].strip())
            fresh = [f"{name}: {text}"] if inline else [f"{name}:", *text.split("\n")]
            gap = len(kept) - len("\n".join(kept).rstrip("\n").split("\n"))
            fresh += [""] * gap
            if "\n".join(fresh).split() != "\n".join(kept).split():
                changed.append(name)
                kept = fresh
        lines += kept
    return "\n".join(lines), tuple(changed)


def _section_text(lines: list[str]) -> str:
    """One section's text for a diff: its head line and body, without the blank lines that
    only lay it out against the next section."""
    return "\n".join(lines).strip("\n")


def section_diff(before: str, after: str, names: tuple[str, ...]) -> tuple[PromptSectionDiff, ...]:
    """Each named section whose text the merged result changed, before and after.

    This reads the merged prompt, not the model's answer, so a section that the model left
    out and the studio kept shows no change. A layout-only change shows none either.
    """
    _, old = _sections(before, names)
    _, new = _sections(after, names)
    diffs = []
    for name in names:
        old_text = _section_text(old.get(name, []))
        new_text = _section_text(new.get(name, []))
        if old_text != new_text:
            diffs.append(PromptSectionDiff(name, old_text, new_text))
    return tuple(diffs)


def _names_section(instruction: str, name: str) -> bool:
    folded = _fold(instruction.casefold())
    variants = (name.casefold(), name.replace("_", " ").casefold(), name.replace("_", "-").casefold())
    return any(variant in folded for variant in variants)


def unnamed_sections(changed: tuple[str, ...], instruction: str) -> tuple[str, ...]:
    """The changed sections whose names the instruction does not hold.

    The studio reads only the section names. A name that the instruction does not hold is a
    structural warning, not a claim that the change is wrong. An instruction that names no
    section therefore warns about each section that changed.
    """
    return tuple(name for name in changed if not _names_section(instruction, name))


def unnamed_sections_warning(names: tuple[str, ...]) -> str:
    """One sentence for a change outside the sections that the instruction named."""
    listed = ", ".join(names)
    noun = "a section" if len(names) == 1 else "sections"
    return f"The model changed {noun} the instruction did not name: {listed}. Check the prompt."
