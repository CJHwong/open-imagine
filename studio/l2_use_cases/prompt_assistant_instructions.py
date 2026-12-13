"""The behaviour rules of Enhance and Refine, apart from any model's prompting guide.

The system text puts the target model's guide first and the operation's rules after it. The
guide is the long, fixed part, so a model that keeps a prefix cache reads it once for both
operations of one mode.
"""

import re

from studio.l1_entities.language_capabilities import ENHANCE
from studio.l1_entities.prompt_profile import ProfileMode, PromptGuide

# A quoted line in the request, such as `She says "Two more minutes!"`. The task treats
# every such line as dialogue, because the user quotes it to be spoken.
_QUOTED_LINE = re.compile(r'"([^"\n]+)"')
# The reply keeps spoken words in the guide's own tag. The tag may hold a note beside the
# words, such as a language marker, so the check looks inside the whole tag.
_DIALOGUE_TAG = re.compile(r"<d>(.*?)</d>", re.IGNORECASE | re.DOTALL)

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
) -> str:
    lines = [f"Mode: {mode.id.upper()} ({mode.label})"]
    if duration_seconds is not None:
        lines.append(f"Duration: {duration_seconds:g} seconds")
    if images:
        labels = ", ".join(f"<Picture {index}>" for index in range(1, images + 1))
        lines.append(f"Attached pictures, in order: {labels}. In this mode a picture is {mode.images}.")
    elif mode.takes_images:
        lines.append(
            f"No pictures are attached. In this mode a picture is {mode.images}. "
            "Keep each picture label, subject label and subject description of the prompt as it is."
        )
    if operation == ENHANCE:
        lines += ["", "Request:", prompt.strip()]
    else:
        lines += ["", "Existing prompt:", prompt.strip(), "", "Instruction:", instruction.strip()]
    return "\n".join(lines)


def quoted_lines(*texts: str) -> tuple[str, ...]:
    """The distinct lines inside double quotes, in the order the request gives them.

    The task defines a quoted line as text inside double quotes. Whitespace is folded to
    single spaces, so a line that wraps in the request still matches the reply.
    """
    lines: list[str] = []
    for text in texts:
        for match in _QUOTED_LINE.finditer(text):
            line = " ".join(match.group(1).split())
            if line and line not in lines:
                lines.append(line)
    return tuple(lines)


def missing_dialogue(answer: str, quoted: tuple[str, ...]) -> tuple[str, ...]:
    """The quoted lines that do not appear inside a `<d>` tag of the answer.

    A line matches when it is a substring of a tag's text, so a tag may add a language
    note beside the words. The match is case-sensitive: the guide asks for the words
    verbatim, and a translation or a recased line is not the request's line.
    """
    spoken = [" ".join(match.split()) for match in _DIALOGUE_TAG.findall(answer)]
    return tuple(line for line in quoted if not any(line in one for one in spoken))


def dialogue_warning(missing: tuple[str, ...]) -> str:
    """One sentence that names every quoted line the model failed to keep in a `<d>` tag."""
    lines = "; ".join(f'"{line}"' for line in missing)
    return f"The model did not keep the quoted line(s) inside a <d> tag: {lines}. The prompt was kept as written."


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
