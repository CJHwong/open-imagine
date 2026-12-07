# ruff: noqa: RUF001
"""How long a text takes to say, and where to split a text too long for one call.

AuK does not choose a length: it fills the length it is given. So the length is
estimated from the text. The rates were measured on AuK's own clones: 5.3 Han
characters per second. English is 2.7 words per second.

The length is a window the words are fitted into, so a window that is too short cuts the
end of the last word. A six-character clone with a 1.14 s window lost its last character
in 3 of 8 runs. With 1.5 s it lost none in 8 runs, so no window is shorter than that.

One call holds about 25 seconds: a 24-second clone read 6 of 6 hard words. Longer
text is split at sentence ends, and a sentence still too long at clause marks.

The Mac splits at 15 seconds. A 224-word design at 25-second calls needs a 40.6 GiB estimate,
48.6 with the reserve, and an idle 64 GiB M5 Pro has about 46 free, so the check refused it.
At 15 seconds it needs 34.0, and it ran 0.8 s slower cold with no swap. CUDA keeps 25 seconds,
the length of the output the user listened to and kept. A requested length still makes one call
of up to 25 seconds on the Mac: only the automatic split moved.
"""

import re

HAN_PER_SECOND = 5.3
WORDS_PER_SECOND = 2.7
MIN_SECONDS = 1.5
CUDA_CHUNK_SECONDS = 25.0
MLX_CHUNK_SECONDS = 15.0
# A requested length is one call on every platform, so a text up to this length is not split.
REQUESTED_CALL_SECONDS = 25.0

HAN = re.compile(r"[㐀-䶿一-鿿]")
WORD = re.compile(r"[A-Za-z0-9]+(?:['.][A-Za-z0-9]+)*")
SENTENCE_END = re.compile(r"(?<=[。！？!?；;])|(?<=\.)\s+|\n+")
CLAUSE_END = re.compile(r"(?<=[，、,：:])")


def estimate_seconds(text: str) -> float:
    return max(MIN_SECONDS, len(HAN.findall(text)) / HAN_PER_SECOND + len(WORD.findall(text)) / WORDS_PER_SECOND)


def _split_long(piece: str, chunk_seconds: float) -> list[str]:
    if estimate_seconds(piece) <= chunk_seconds:
        return [piece]
    return [part for part in CLAUSE_END.split(piece) if part.strip()]


def chunk_text(text: str, chunk_seconds: float) -> list[str]:
    """Group sentences into chunks of up to chunk_seconds of speech each."""
    pieces = [
        part
        for sentence in SENTENCE_END.split(text)
        if sentence.strip()
        for part in _split_long(sentence.strip(), chunk_seconds)
    ]
    chunks: list[str] = []
    for piece in pieces:
        if chunks:
            # Measure the chunk as it will be spoken: without its space, "line.Please" reads as one word.
            joined = chunks[-1] + (" " if WORD.match(piece) else "") + piece
            if estimate_seconds(joined) <= chunk_seconds:
                chunks[-1] = joined
                continue
        chunks.append(piece)
    return chunks
