"""The behaviour rules of Enhance and Refine, apart from any model's prompting guide.

The system text puts the target model's guide first and the operation's rules after it. The
guide is the long, fixed part, so a model that keeps a prefix cache reads it once for both
operations of one mode.
"""

import re

from studio.l1_entities.language_capabilities import ENHANCE
from studio.l1_entities.prompt_assistance import PromptReference
from studio.l1_entities.prompt_profile import ProfileMode, PromptGuide

# Quoted text in the request. It may be a spoken line or the visible words on a sign, so the
# check asks only that the words survive. It does not decide which of them are spoken.
_QUOTED_LINE = re.compile(r'"([^"\n]+)"')
# The guide's tag for spoken words.
_DIALOGUE_TAG = re.compile(r"<d>(.*?)</d>", re.IGNORECASE | re.DOTALL)
_OPEN_TAG = re.compile(r"<d>", re.IGNORECASE)
_CLOSE_TAG = re.compile(r"</d>", re.IGNORECASE)
# An instruction that asks to replace an existing line. Such a line is not protected: the
# user asked for the change, so the old words are allowed to go.
_REPLACEMENT_CUES = (
    "replace",
    "rewrite the line",
    "change the line",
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
- If pictures are attached, read them. Refer to each by its label as the guide says.
- Output the prompt only. No preamble, no notes, no Markdown code fences."""

REFINE_RULES = """\
TASK: REFINE
Revise the existing prompt as the instruction says.
- Change only what the instruction asks for. Copy every other sentence word for word.
- If the instruction changes something the prompt already states, replace that statement.
  For example, a camera move replaces "Fixed camera"; do not keep both.
- Keep the structure, field names, labels and order of the existing prompt.
- If the change touches timing, keep the total duration.
- If pictures are attached, read them only where the instruction refers to them.
- Output the whole revised prompt only. No preamble, no notes, no Markdown code fences."""


def system_text(operation: str, guide: PromptGuide) -> str:
    rules = ENHANCE_RULES if operation == ENHANCE else REFINE_RULES
    return f"{GUIDE_HEADER}\n\n<guide>\n{guide.text.strip()}\n</guide>\n\n{rules}"


def user_text(
    operation: str,
    prompt: str,
    instruction: str,
    mode: ProfileMode,
    images: int,
    duration_seconds: float | None,
    references: tuple[PromptReference, ...] = (),
) -> str:
    lines = [f"Mode: {mode.id.upper()} ({mode.label})"]
    if duration_seconds is not None:
        lines.append(f"Duration: {duration_seconds:g} seconds")
    picture_labels = [reference.label for reference in references if reference.kind == "picture"]
    attached = picture_labels[:images]
    unseen = [reference for reference in references if reference.label not in set(attached)]
    if images:
        labels = attached or [f"<Picture {index}>" for index in range(1, images + 1)]
        lines.append(f"Attached pictures, in order: {', '.join(labels)}. In this mode a picture is {mode.images}.")
    elif mode.takes_images:
        lines.append(
            f"No pictures are attached. In this mode a picture is {mode.images}. "
            "Keep each picture label, subject label and subject description of the prompt as it is."
        )
    if unseen:
        described = ", ".join(f"{reference.label} ({reference.kind})" for reference in unseen)
        lines.append(
            f"This run also takes these references, whose media you did not receive: {described}. "
            "Refer to each by its label; do not describe its contents."
        )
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
    """Whether the instruction asks to replace an existing line, so the old line may go."""
    folded = instruction.casefold()
    return any(cue in folded for cue in _REPLACEMENT_CUES)


def missing_text(answer: str, lines: tuple[str, ...]) -> tuple[str, ...]:
    """The protected texts that do not appear anywhere in the answer.

    Presence is the check, not a `<d>` tag. A quoted sign must stay a sign; requiring a
    tag would make the model speak it. The match is case-sensitive: the guide asks for
    the words verbatim, and a translation or a recased line is not the request's text.
    """
    folded = _fold(answer)
    return tuple(line for line in lines if line not in folded)


def malformed_dialogue_tags(answer: str) -> bool:
    """True when a `<d>` tag opens without closing, or closes without opening.

    A model can write `[/d]`, as Gemma 4 E4B did on the Mac, and the words still appear,
    so the presence check cannot see it. The counts can.
    """
    return len(_OPEN_TAG.findall(answer)) != len(_CLOSE_TAG.findall(answer))


def malformed_warning() -> str:
    """One sentence for an answer that still has an unclosed `<d>` tag after one retry."""
    return "The model wrote an unclosed <d> tag. The prompt was kept as written."


def missing_text_warning(missing: tuple[str, ...]) -> str:
    """One sentence that names every protected text the model dropped or rewrote."""
    lines = "; ".join(f'"{line}"' for line in missing)
    return f"The model did not keep the quoted text verbatim: {lines}. The prompt was kept as written."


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
