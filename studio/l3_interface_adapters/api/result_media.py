"""Earlier results as the media of a new video run, and the record of what a run read.

A video run body can name an earlier result where it would carry bytes: its source, a listed
reference, a picture, a keyframe or its audio track. The result is read for the caller as
`operation_result` reads it, so a private result answers only the key that owns it, and anyone
else gets the answer for an operation that does not exist. The bytes replace the name before
the run is reserved, because the studio never keeps the key for the run to read it later.

The record says which media a run read, in which order and in which role, so a client can build
the request again. It holds ids, never bytes or paths. A private operation stores no record.
"""

import base64
from collections.abc import Callable, Mapping
from typing import Any

from studio.l1_entities.errors import InvalidJob
from studio.l1_entities.music_job import MusicResult
from studio.l1_entities.reference import AUDIO, KEYFRAME, PICTURE, VIDEO
from studio.l1_entities.video_capabilities import MAX_CLIP_MEGABYTES
from studio.l1_entities.video_job import VideoResult
from studio.l1_entities.voice_job import SpeechResult

MEGABYTE = 1024 * 1024
RESULT_LIMIT = 24
"""The most results one run body, or one batch item, may name. It is checked before any read,
so a short body cannot make the studio read one large result many times."""
RESULT_BYTES = int(MAX_CLIP_MEGABYTES * MEGABYTE)
"""The most bytes the results of one run body, or one batch item, may add up to. It is the
largest budget a video model may declare, and the run checks its own budget again."""
ORIGINS = "_reference_origins"
"""The key under which the resolver tells `reserve` which entries came from a result. A client
cannot set it: the resolver removes any value a body carries before it writes its own."""
MEDIA_FIELDS = ("data", "image")

Reader = Callable[[str, int | None], Any]
"""Reads an earlier result for the caller: an operation id and an item number, or None."""


def resolve_request(request: Mapping[str, object], read: "Reader | ResultReads") -> dict[str, Any]:
    """The request with every medium that names an earlier result replaced by its bytes. Pass
    one `ResultReads` for a whole body, so its batch items share each read and each copy. The
    budget stays this request's own: a batch item counts the results it names, as on main."""
    reads = read if isinstance(read, ResultReads) else ResultReads(read)
    resolved = {key: value for key, value in request.items() if key != ORIGINS}
    named = _named_count(request)
    if named > RESULT_LIMIT:
        raise InvalidJob(f"One video run may name at most {RESULT_LIMIT} earlier results.")
    if not named:
        return resolved
    budget = _Budget()
    origins: dict[str, Any] = {}
    for field, kind, what in (("source", VIDEO, "source clip"), ("audio", AUDIO, "audio track")):
        value = request.get(field)
        if isinstance(value, Mapping) and "result_id" in value:
            resolved[field], origins[field] = _read(value, field, kind, what, reads, budget)
    for field in ("pictures", "references"):
        values = request.get(field)
        if isinstance(values, list) and any(_names(value) for value in values):
            resolved[field], origins[field] = _read_list(values, field, reads, budget)
    resolved[ORIGINS] = origins
    return resolved


def _named_count(request: Mapping[str, object]) -> int:
    count = sum(_names(request.get(field)) for field in ("source", "audio"))
    for field in ("pictures", "references"):
        values = request.get(field)
        count += sum(_names(value) for value in values) if isinstance(values, list) else 0
    return count


def _names(value) -> bool:
    return isinstance(value, Mapping) and "result_id" in value


def _read_list(values: list, field: str, reads: "ResultReads", budget: "_Budget") -> tuple[list, list]:
    resolved, origins = [], []
    for value in values:
        if not _names(value):
            resolved.append(value)
            origins.append(None)
            continue
        kind = PICTURE if field == "pictures" else value.get("kind") or KEYFRAME
        entry, origin = _read(value, field, kind, _what(kind), reads, budget)
        resolved.append(entry)
        origins.append(origin)
    return resolved, origins


KIND_ECHO = 32
WHATS = {VIDEO: "reference clip", AUDIO: "audio reference", PICTURE: "picture", KEYFRAME: "keyframe"}


def _what(kind) -> str:
    # A kind that is not a string, such as a list, cannot be a dict key, and is no kind at all.
    # The answer names a short kind only: a five-megabyte kind must not come back in the error.
    if not isinstance(kind, str) or kind not in WHATS:
        named = repr(kind) if isinstance(kind, str) and len(kind) <= KIND_ECHO else "that kind of"
        raise InvalidJob(f"A {named} reference cannot name an earlier result.")
    return WHATS[kind]


NAMING = frozenset(("result_id", "item"))
FIELD_KEYS = {"source": NAMING, "audio": NAMING | {"role", "start_seconds"}}
"""The keys a source or an audio track that names a result may carry. The resolver writes the
name and the bytes, so a client key it does not know is refused, not passed on to the run."""
LISTED_KEYS = {
    PICTURE: NAMING | {"kind"},
    KEYFRAME: NAMING | {"kind", "frame_index", "strength"},
    VIDEO: NAMING | {"kind", "with_sound"},
    AUDIO: NAMING | {"kind"},
}
"""The keys a listed picture or reference that names a result may carry, by its kind."""


def _read(
    value: Mapping, field: str, kind: str, what: str, reads: "ResultReads", budget: "_Budget"
) -> tuple[dict, dict]:
    if any(media in value for media in MEDIA_FIELDS):
        subject = "source" if field == "source" else what
        raise InvalidJob(f"A {subject} names a result or carries data, not both.")
    _check_keys(value, field, kind, what)
    operation_id = value["result_id"]
    if not isinstance(operation_id, str) or not operation_id:
        raise InvalidJob("result_id must be an operation id")
    item = value.get("item")
    if item is not None and (type(item) is not int or item < 1):
        raise InvalidJob("item must be a whole number from 1")
    media, name = _media(reads, operation_id, item, kind, what)
    if len(media) > RESULT_BYTES:
        raise InvalidJob(f"The {what} is larger than {MAX_CLIP_MEGABYTES:g} MB.")
    budget.spend((operation_id, item), len(media))
    encoded = reads.encoded((operation_id, item), media)
    rest = {key: one for key, one in value.items() if key not in NAMING}
    media_field = "image" if kind in (PICTURE, KEYFRAME) else "data"
    origin = {"result_id": operation_id, **({"item": item} if item is not None else {})}
    return {**rest, "name": name, media_field: encoded}, origin


def _check_keys(value: Mapping, field: str, kind: str, what: str) -> None:
    allowed = FIELD_KEYS[field] if field in FIELD_KEYS else LISTED_KEYS[kind]
    unknown = sorted(str(key) for key in value if key not in allowed)
    if not unknown:
        return
    if field == "source":
        # The text main gave a source with any key beside result_id.
        raise InvalidJob("A source names a result or carries data, not both.")
    article = "An" if what.startswith("a") else "A"
    raise InvalidJob(f"{article} {what} that names a result takes no {', '.join(unknown)}.")


def _media(read: "ResultReads", operation_id: str, item: int | None, kind: str, what: str) -> tuple[bytes, str]:
    """The bytes of one result and the name they travel under. A result that holds more than one
    medium, such as a batch or a chain of images, needs `item`."""
    result = read(operation_id, None)
    if isinstance(result, Mapping) and isinstance(result.get("items"), list):
        result = read(operation_id, _item(item, int(result.get("batch_total") or 0)))
        item = None
    if isinstance(result, Mapping) and isinstance(result.get("images"), list) and result["images"]:
        images = result["images"]
        result = images[_item(item, len(images)) - 1]
    elif item not in (None, 1):
        raise InvalidJob("That result holds one medium. Leave out item, or send 1.")
    return _typed(result, kind, what, operation_id)


def _item(item: int | None, total: int) -> int:
    if item is None:
        if total != 1:
            raise InvalidJob(f"That result holds {total} items. Name one with item, from 1.")
        return 1
    if item > total:
        raise InvalidJob(f"That result holds {total} items. Name one with item, from 1 to {total}.")
    return item


def _typed(result, kind: str, what: str, operation_id: str) -> tuple[bytes, str]:
    if kind == VIDEO:
        if not isinstance(result, VideoResult) or not result.mp4:
            raise InvalidJob(
                "That result holds no video clip. Name a finished video operation."
                if what == "source clip"
                else f"A {what} names a video result. That result holds no video clip."
            )
        return result.mp4, f"{operation_id}.mp4"
    if kind == AUDIO:
        if not isinstance(result, (SpeechResult, MusicResult)) or not result.wav:
            raise InvalidJob(f"An {what} names a voice or music result. That result holds no audio.")
        return result.wav, f"{operation_id}.wav"
    encoded = result.get("png_base64") if isinstance(result, Mapping) else None
    if not isinstance(encoded, str) or not encoded:
        raise InvalidJob(f"A {what} names an image result. That result holds no image.")
    return base64.b64decode(encoded), f"{operation_id}.png"


class ResultReads:
    """The earlier results one request body reads. Each result is read once and encoded once,
    however many entries or batch items name it, so the body holds one copy of it."""

    def __init__(self, read: Reader) -> None:
        self._read = read
        self._results: dict[tuple[str, int | None], Any] = {}
        self._encoded: dict[tuple[str, int | None], str] = {}

    def __call__(self, operation_id: str, item: int | None):
        key = (operation_id, item)
        if key not in self._results:
            self._results[key] = self._read(operation_id, item)
        return self._results[key]

    def encoded(self, named: tuple[str, int | None], media: bytes) -> str:
        """The result's bytes as base64. Every entry that names it gets the same string."""
        if named not in self._encoded:
            self._encoded[named] = base64.b64encode(media).decode("ascii")
        return self._encoded[named]


class _Budget:
    """The bytes one request, or one batch item, reads from results. A result it names twice
    counts once."""

    def __init__(self) -> None:
        self._counted: set[tuple[str, int | None]] = set()
        self.spent = 0

    def spend(self, named: tuple[str, int | None], size: int) -> None:
        if named in self._counted:
            return
        self._counted.add(named)
        self.spent += size
        if self.spent > RESULT_BYTES:
            raise InvalidJob(f"The earlier results one video run reads add up to more than {MAX_CLIP_MEGABYTES:g} MB.")


def reference_record(request: Mapping[str, Any], audio_role: str = "") -> list[dict[str, Any]]:
    """Which media the run read, in each field's order, with what places each one: no bytes, no
    names and no paths. An entry from a result carries that result's `id`; an upload carries none."""
    sent = request.get(ORIGINS)
    origins: Mapping[str, Any] = sent if isinstance(sent, Mapping) else {}
    record = []
    for field in ("pictures", "references"):
        values = request.get(field)
        if not isinstance(values, list):
            continue
        sources = origins.get(field) or [None] * len(values)
        for position, value in enumerate(values):
            if isinstance(value, Mapping):
                record.append(_listed(field, position, value, sources[position]))
    audio = request.get("audio")
    if isinstance(audio, Mapping):
        entry = {"field": "audio", "kind": AUDIO, "role": audio_role, **_identity(origins.get("audio"))}
        if "start_seconds" in audio:
            entry["start_seconds"] = audio["start_seconds"]
        record.append(entry)
    for field in ("source", "clip"):
        value = request.get(field)
        if isinstance(value, Mapping):
            record.append({"field": field, "kind": field, **_identity(origins.get(field))})
    return record


def _listed(field: str, position: int, value: Mapping, origin) -> dict[str, Any]:
    kind = PICTURE if field == "pictures" else value.get("kind") or KEYFRAME
    entry: dict[str, Any] = {"field": field, "position": position, "kind": kind}
    if kind == KEYFRAME:
        entry.update(frame_index=value.get("frame_index"), strength=value.get("strength"))
    if kind == VIDEO:
        entry["with_sound"] = value.get("with_sound", False) is True
    return {**entry, **_identity(origin)}


def _identity(origin) -> dict[str, Any]:
    if isinstance(origin, Mapping):
        return {"origin": "result", "id": origin["result_id"], **({"item": origin["item"]} if "item" in origin else {})}
    # An upload is named by its origin only: a digest of its bytes would let anyone who reads the
    # run confirm a guess at what the caller uploaded.
    return {"origin": "upload"}
