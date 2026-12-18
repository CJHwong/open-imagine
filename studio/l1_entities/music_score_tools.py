"""ABC score tools: transpose, vocal octave shift and score-level mashup.

The transpose and vocal shift follow the pinned acemusic.cover.transpose module
(Apache-2.0, ACE-Music/ACE-Music-V1-Flash). Mashup combines two validated ABC scores
without audio stem separation.
"""

import re

_TOKEN = re.compile(
    r'(?P<quote>"[^"]*")|(?P<deco>![^!\n]*!|\+[^+\n]*\+)|\[(?P<field>[A-Za-z]):(?P<value>[^\]\n]*)\]'
    r"|(?P<bar>\|)|(?P<acc>\^\^|__|\^|_|=)?(?P<letter>[A-Ga-g])(?P<marks>[,']*)"
)
_FIELD = re.compile(r"^([A-Za-z]):(.*)$")
_VOICE = re.compile(r"^\s*V:\s*(\S+)(.*)$")
LETTERS = "CDEFGAB"
NATURAL = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
ACCIDENTAL = {"^^": 2, "^": 1, "=": 0, "_": -1, "__": -2}
SPELL = {2: "^^", 1: "^", 0: "=", -1: "_", -2: "__"}
FIFTHS = {"F": -1, "C": 0, "G": 1, "D": 2, "A": 3, "E": 4, "B": 5}
MODES = {
    "": 0,
    "maj": 0,
    "major": 0,
    "ion": 0,
    "m": -3,
    "min": -3,
    "minor": -3,
    "aeo": -3,
    "dor": -2,
    "phr": -4,
    "lyd": 1,
    "mix": -1,
    "loc": -5,
}
_KEY = re.compile(r"^\s*([A-G])([#b]?)\s*([A-Za-z]*)(.*)$", re.S)


def _height(letter: str, marks: str) -> int:
    return (1 if letter.islower() else 0) + marks.count("'") - marks.count(",")


def _spell(letter: str, height: int) -> str:
    if height >= 1:
        return letter.lower() + "'" * (height - 1)
    return letter.upper() + "," * -height


def vocal_voice(abc: str):
    voices = [(m[1], m[2]) for m in map(_VOICE.match, abc.splitlines()) if m]
    if not voices:
        return None
    for ident, rest in voices:
        if "vocal" in (ident + rest).lower() or "voice" in (ident + rest).lower():
            return ident
    return voices[0][0]


def _lines_by_voice(abc: str):
    declared = [m[1] for m in map(_VOICE.match, abc.splitlines()) if m]
    current, in_body = None, False
    for line in abc.split("\n"):
        voice = _VOICE.match(line)
        if voice:
            current = voice[1]
            yield line, False, current
            continue
        field = _FIELD.match(line)
        if field and not line.startswith("|"):
            if field[1] == "K" and not in_body:
                in_body = True
                current = declared[0] if declared else None
            yield line, False, current
            continue
        yield line, in_body, current


def shift_vocal(abc: str, octaves: int) -> str:
    if not octaves:
        return abc
    target = vocal_voice(abc)

    def note(match):
        if match["letter"] is None:
            return match[0]
        height = _height(match["letter"], match["marks"]) + octaves
        return (match["acc"] or "") + _spell(match["letter"], height)

    lines = []
    for line, music, voice in _lines_by_voice(abc):
        if music and (target is None or voice == target):
            body, sep, comment = line.partition("%")
            line = _TOKEN.sub(note, body) + sep + comment
        lines.append(line)
    return "\n".join(lines)


class Key:
    def __init__(self, value: str):
        match = _KEY.match(value)
        if not match:
            self.tonic = None
            self.rest = value
            self.fifths = 0
            return
        self.tonic = match[1] + match[2]
        self.mode = match[3]
        self.rest = match[4]
        name = self.mode.lower()
        mode = MODES.get(name, MODES.get(name[:3], 0))
        self.tonic_fifths = FIFTHS[match[1]] + 7 * {"#": 1, "b": -1, "": 0}[match[2]]
        self.fifths = self.tonic_fifths + mode

    def signature(self) -> dict:
        sharps, flats = "FCGDAEB", "BEADGCF"
        if self.fifths >= 0:
            return {letter: 1 for letter in sharps[: self.fifths]}
        return {letter: -1 for letter in flats[: -self.fifths]}

    def moved(self, semitones: int) -> "Key":
        key = Key.__new__(Key)
        key.mode, key.rest = getattr(self, "mode", ""), self.rest
        if self.tonic is None:
            key.tonic, key.fifths = None, 0
            return key
        mode = self.fifths - self.tonic_fifths
        fifths = self.fifths + 7 * semitones
        fifths = (fifths + 5) % 12 - 5
        key.fifths = fifths
        key.tonic_fifths = fifths - mode
        letter = "FCGDAEB"[(key.tonic_fifths + 1) % 7]
        accidental = (key.tonic_fifths + 1) // 7
        key.tonic = letter + {1: "#", -1: "b", 0: ""}.get(
            accidental, "#" * accidental if accidental > 0 else "b" * -accidental
        )
        return key

    def value(self) -> str:
        return self.rest if self.tonic is None else self.tonic + self.mode + self.rest


def _steps(old: Key, new: Key, semitones: int) -> int:
    if old.tonic is None or new.tonic is None:
        return round(semitones * 7 / 12)
    diff = (LETTERS.index(new.tonic[0]) - LETTERS.index(old.tonic[0])) % 7
    octaves = semitones // 12
    candidates = [diff + 7 * (octaves + k) for k in (-1, 0, 1)]
    return min(candidates, key=lambda steps: abs(steps * 12 / 7 - semitones))


def _move_chord(name: str, semitones: int, steps: int) -> str:
    text = name[1:-1]
    if not text or text[0] in "^_<>@":
        return name

    def root(match):
        letter, accidental = match[1], {"#": 1, "b": -1, "": 0}[match[2]]
        pitch = NATURAL[letter] + accidental + semitones
        new = LETTERS[(LETTERS.index(letter) + steps) % 7]
        shift = (pitch - NATURAL[new] + 6) % 12 - 6
        if abs(shift) > 2:
            return match[0]
        return new + ("#" * shift if shift > 0 else "b" * -shift)

    return '"' + re.sub(r"(?:(?<=^)|(?<=/))([A-G])([#b]?)", root, text) + '"'


def transpose(abc: str, semitones: int) -> str:
    if not semitones:
        return abc
    lines = []
    old = new = Key("C")
    steps = _steps(old, old.moved(semitones), semitones)
    voice_keys = {}
    for line, music, voice in _lines_by_voice(abc):
        field = _FIELD.match(line)
        if field and field[1] == "K" and not line.startswith("|"):
            old = Key(field[2])
            new = old.moved(semitones)
            steps = _steps(old, new, semitones)
            voice_keys.clear()
            lines.append("K:" + new.value())
            continue
        if not music:
            lines.append(line)
            continue
        state = voice_keys.setdefault(voice, {"old": old, "new": new, "steps": steps})
        body, sep, comment = line.partition("%")
        lines.append(_transpose_music(body, semitones, state) + sep + comment)
    return "\n".join(lines)


def _transpose_music(body: str, semitones: int, state: dict) -> str:
    read, wrote = {}, {}

    def token(match):
        if match["quote"]:
            return _move_chord(match["quote"], semitones, state["steps"])
        if match["field"]:
            if match["field"] == "K":
                state["old"] = Key(match["value"])
                state["new"] = state["old"].moved(semitones)
                state["steps"] = _steps(state["old"], state["new"], semitones)
                read.clear()
                wrote.clear()
                return f"[K:{state['new'].value()}]"
            return match[0]
        if match["bar"]:
            read.clear()
            wrote.clear()
            return match[0]
        if match["letter"] is None:
            return match[0]
        letter = match["letter"].upper()
        height = _height(match["letter"], match["marks"])
        if match["acc"]:
            read[(letter, height)] = ACCIDENTAL[match["acc"]]
        accidental = read.get((letter, height), state["old"].signature().get(letter, 0))
        pitch = 12 * height + NATURAL[letter] + accidental + semitones
        index = LETTERS.index(letter) + 7 * height + state["steps"]
        new_letter, new_height = LETTERS[index % 7], index // 7
        new_accidental = pitch - 12 * new_height - NATURAL[new_letter]
        if abs(new_accidental) >= 2:
            for candidate in range(index - 1, index + 2):
                cand_letter, cand_height = LETTERS[candidate % 7], candidate // 7
                cand_acc = pitch - 12 * cand_height - NATURAL[cand_letter]
                if -1 <= cand_acc <= 1:
                    new_letter, new_height, new_accidental = cand_letter, cand_height, cand_acc
                    break
        if new_accidental not in SPELL:
            return match[0]
        implied = wrote.get((new_letter, new_height), state["new"].signature().get(new_letter, 0))
        prefix = ""
        if new_accidental != implied:
            prefix = SPELL[new_accidental]
            wrote[(new_letter, new_height)] = new_accidental
        return prefix + _spell(new_letter, new_height)

    return _TOKEN.sub(token, body)


def transform_score(abc: str, semitones: int = 0, octaves: int = 0) -> str:
    """Validate an ABC transform and return the changed score."""
    if not isinstance(abc, str) or not abc.strip():
        raise ValueError("A score is required.")
    if type(semitones) is not int or not -12 <= semitones <= 12:
        raise ValueError("score_semitones must be a whole number from -12 to 12.")
    if type(octaves) is not int or not -2 <= octaves <= 2:
        raise ValueError("score_octaves must be a whole number from -2 to 2.")
    return shift_vocal(transpose(abc, semitones), octaves)


def _score_parts(abc: str) -> tuple[list[str], list[str], dict[str, str]]:
    if not isinstance(abc, str) or not abc.strip() or len(abc) > 100000:
        raise ValueError("Each mashup score must contain 1 to 100000 characters.")
    lines = abc.splitlines()
    header, body, fields = [], [], {}
    in_body = False
    for line in lines:
        match = _FIELD.match(line)
        if match and not line.startswith("|"):
            key, value = match[1], match[2].strip()
            if key == "K" and not in_body:
                in_body = True
                fields.setdefault("K", value)
                header.append(line)
                continue
            if not in_body:
                if key in ("M", "L", "Q", "K"):
                    fields.setdefault(key, value)
                header.append(line)
                continue
        if in_body or not line.strip() or _VOICE.match(line):
            if in_body:
                body.append(line)
            continue
        if "|" in line:
            in_body = True
            body.append(line)
    if not in_body or "K" not in fields:
        raise ValueError("Each mashup score needs a K: header and at least one complete bar.")
    if not any("|" in line for line in body):
        raise ValueError("Each mashup score needs at least one complete bar.")
    return header, body, fields


def _music_lines(body: list[str], wanted: set[str] | None = None) -> list[str]:
    selected, current = [], None
    for line in body:
        voice = _VOICE.match(line)
        if voice:
            current = voice[1]
            continue
        if wanted is not None and current not in wanted:
            continue
        field = _FIELD.match(line)
        if field and not line.startswith("|"):
            continue
        if line.strip():
            selected.append(line)
    if not selected and wanted is not None:
        return []
    return selected


def _voice_ids(body: list[str]) -> list[str]:
    return [m[1] for m in map(_VOICE.match, body) if m]


def mashup_scores(melody: str, accompaniment: str) -> str:
    """Combine two ABC scores into a two-voice score with shared key, meter, length and tempo."""
    _, melody_body, melody_fields = _score_parts(melody)
    _, accompaniment_body, accompaniment_fields = _score_parts(accompaniment)
    for name in ("K", "M", "L", "Q"):
        left, right = melody_fields.get(name), accompaniment_fields.get(name)
        if left and right and left != right:
            raise ValueError(
                f"Mashup needs matching {name}: values ({left} and {right}). Transpose or edit a score first."
            )
    fields = {}
    for name in ("M", "L", "Q", "K"):
        value = melody_fields.get(name) or accompaniment_fields.get(name)
        if value:
            fields[name] = value
    melody_target = vocal_voice(melody)
    melody_lines = _music_lines(melody_body, {melody_target} if melody_target else None)
    if not melody_lines:
        raise ValueError("The melody score has no music in its vocal voice.")
    voices = _voice_ids(accompaniment_body)
    non_vocal = {voice for voice in voices if "vocal" not in voice.lower() and "voice" not in voice.lower()}
    accompaniment_lines = _music_lines(accompaniment_body, non_vocal) if non_vocal else _music_lines(accompaniment_body)
    if not accompaniment_lines:
        raise ValueError("The accompaniment score has no music.")
    lines = ["X:1", "T:Mashup"]
    for name in ("M", "L", "Q"):
        if fields.get(name):
            lines.append(f"{name}:{fields[name]}")
    lines += ['V:Vocal name="Vocal Melody" snm="Vocal"', 'V:Ins name="Accompaniment" snm="Inst."', f"K:{fields['K']}"]
    lines.append("V:Vocal")
    lines.extend(melody_lines)
    lines.append("V:Ins")
    lines.extend(accompaniment_lines)
    return "\n".join(lines) + "\n"
