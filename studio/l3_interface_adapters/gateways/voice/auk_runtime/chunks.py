# ruff: noqa: RUF001
"""How long a text takes to say, and where to split a text too long for one call.

AuK does not choose a length: it fills the length it is given. So the length is
estimated from the text. The rates were measured on AuK's own clones: 5.3 Han
characters per second. English is 2.7 words per second.

The length is a window the words are fitted into, so a window that is too short cuts the
end of the last word. A six-character clone with a 1.14 s window lost its last character
in 3 of 8 runs. With 1.5 s it lost none in 8 runs, so no window is shorter than that.

One call holds about 25 seconds: a 24-second clone read 6 of 6 hard words. Longer
text is split at sentence ends, a sentence still too long at clause marks, and a clause still
too long between its words. Han text has no spaces, so it splits between characters.

The Mac splits at 12 seconds. A 224-word design at 25-second calls needs a 40.6 GiB estimate,
48.6 with the reserve, and an idle 64 GiB M5 Pro has about 46 free, so the check refused it.
At 15 seconds it needed 34.0, and it ran 0.8 s slower cold with no swap. At 12 seconds an
automatic design needs at most 32.0, so a Mac with 40 GiB free admits every one. CUDA keeps
25 seconds, the length of the output the user listened to and kept. A requested length still
makes one call of up to 25 seconds on the Mac: only the automatic split moved.
"""

import re

from studio.l1_entities.voice_capabilities import HAN_RANGE, WORD, SpeechRate

HAN_PER_SECOND = 5.3
WORDS_PER_SECOND = 2.7
MIN_SECONDS = 1.5
# The capability record publishes the same rates, so the page prices an automatic length. It
# prices the whole script, where the engine sizes each call and joins them with a short gap, so
# a script of several calls can run a little longer: a short last call still takes the floor.
AUK_SPEECH_RATE = SpeechRate(HAN_PER_SECOND, WORDS_PER_SECOND, MIN_SECONDS)
CUDA_CHUNK_SECONDS = 25.0
MLX_CHUNK_SECONDS = 12.0
# A requested length is one call on every platform, so a text up to this length is not split.
REQUESTED_CALL_SECONDS = 25.0

SENTENCE_END = re.compile(r"(?<=[。！？!?；;])|(?<=\.)\s+|\n+")
CLAUSE_END = re.compile(r"(?<=[，、,：:])")
# One Han character, or one run of other characters.
SPEECH_UNIT = re.compile(rf"[{HAN_RANGE}]|[^\s{HAN_RANGE}]+")


def estimate_seconds(text: str) -> float:
    return AUK_SPEECH_RATE.seconds(text)


def _glue(piece: str) -> str:
    """The space a sentence or clause takes before it: none before Han text."""
    return " " if WORD.match(piece) else ""


def _pieces(sentence: str, chunk_seconds: float) -> list[tuple[str, str]]:
    """The sentence, its clauses when it is too long, and the words of a clause still too long.
    Each piece carries the space it takes before it."""
    if estimate_seconds(sentence) <= chunk_seconds:
        return [(_glue(sentence), sentence)]
    clauses = [part for part in CLAUSE_END.split(sentence) if part.strip()]
    return [piece for clause in clauses for piece in _clause_pieces(clause, chunk_seconds)]


def _clause_pieces(clause: str, chunk_seconds: float) -> list[tuple[str, str]]:
    """A clause that fits stays whole. A longer one gives its words, or its Han characters,
    each with the space the text had before it."""
    if estimate_seconds(clause) <= chunk_seconds:
        return [(_glue(clause), clause)]
    pieces = []
    for unit in SPEECH_UNIT.finditer(clause):
        start = unit.start()
        glue = _glue(unit[0]) if start == 0 else " " * clause[start - 1].isspace()
        pieces.append((glue, unit[0]))
    return pieces


def chunk_text(text: str, chunk_seconds: float) -> list[str]:
    """Group sentences into chunks of up to chunk_seconds of speech each."""
    pieces = [
        piece
        for sentence in SENTENCE_END.split(text)
        if sentence.strip()
        for piece in _pieces(sentence.strip(), chunk_seconds)
    ]
    chunks: list[str] = []
    for glue, piece in pieces:
        if chunks:
            # Measure the chunk as it will be spoken: without its space, "line.Please" reads as one word.
            joined = chunks[-1] + glue + piece
            if estimate_seconds(joined) <= chunk_seconds:
                chunks[-1] = joined
                continue
        chunks.append(piece)
    return chunks
