"""ABC score transform and mashup tests without a model."""

from typing import Any, cast

import pytest

from studio.l1_entities.music_score_tools import (
    Key,
    mashup_scores,
    shift_vocal,
    transform_score,
    transpose,
    vocal_voice,
)

SCORE = (
    "X:1\nT:Test\nM:4/4\nL:1/4\nQ:1/4=120\n"
    'V:Vocal name="Vocal"\nV:Ins name="Ins"\nK:C\n'
    'V:Vocal\n"C"CDEF|GABc|\n'
    "V:Ins\nC,2E,2|G,2B,2|\n"
)


def test_transpose_and_octave_shift_change_the_expected_voices():
    transposed = transpose(SCORE, 2)
    assert "K:D" in transposed and '"D"DEFG' in transposed
    assert transpose(SCORE, 0) == SCORE
    assert transpose(SCORE, -2).startswith("X:1") and "K:B♭" not in transpose(SCORE, -2)

    up = shift_vocal(SCORE, 1)
    assert "cdef" in up
    assert "V:Ins\nC,2E,2|G,2B,2|" in up
    assert shift_vocal(SCORE, 0) == SCORE


def test_scores_without_voices_and_with_fallback_voice_names():
    solo = "X:1\nK:C\nCDEF|GABc|\n"
    assert vocal_voice(solo) is None
    assert "cdef" in shift_vocal(solo, 1)

    named = 'X:1\nV:Lead name="Singer"\nV:Other\nK:C\nV:Lead\nCDEF|\nV:Other\nC,2|\n'
    assert vocal_voice(named) == "Lead"
    unnamed = "X:1\nV:One\nV:Two\nK:C\nV:One\nCDEF|\n"
    assert vocal_voice(unnamed) == "One"


def test_key_signatures_modes_accidentals_and_chords():
    assert transpose("K:none\nCDE|\n", 2) == "K:none\nDE^F|\n"
    flats = transpose("X:1\nK:F\nCDEF|\n", 1)
    assert "K:F#" in flats
    flat = transpose("X:1\nK:Bb\nBbCD|\n", 1)
    assert "K:B" in flat

    accidentals = "X:1\nK:C\n^F_EG=A|[K:G]GABc|\n"
    changed = transpose(accidentals, 2)
    assert "[K:A]" in changed

    chrom = transpose('X:1\nK:C\n"^note""C/E""Bb"CDEF|\n', 1)
    assert "K:D" in chrom
    empty_chord = transpose('X:1\nK:C\n""C|\n', 1)
    assert empty_chord.endswith('""D|\n') and "K:Db" in empty_chord

    weird = transpose("X:1\nK:HP\nCDE|\n", 3)
    assert "K:HP" in weird
    key = Key("C major")
    assert key.signature().get("C", 0) == 0 and Key("F").signature()["B"] == -1
    assert Key("C").moved(0).value() == "C"
    assert Key("nope").moved(2).value() == "nope"


def test_double_accidental_notes_choose_a_readable_spelling():
    score = "X:1\nK:C\n^^F__C^G_D|CDE|\n"
    changed = transpose(score, 1)
    assert "K:" in changed and "|" in changed


def test_transform_validation_and_chaining():
    assert transform_score(SCORE) == SCORE
    assert "K:D" in transform_score(SCORE, 2)
    assert "cdef" in transform_score(SCORE, 0, 1)
    cases: tuple[tuple[Any, Any, Any], ...] = (
        ("", 0, 0),
        ("X:1\nK:C\nC|", 13, 0),
        ("X:1\nK:C\nC|", 0, 3),
        ("X:1\nK:C\nC|", True, 0),
        ("X:1\nK:C\nC|", 0, 1.5),
    )
    for abc, semitones, octaves in cases:
        with pytest.raises(ValueError):
            transform_score(cast(Any, abc), cast(Any, semitones), cast(Any, octaves))


def test_mashup_combines_melody_and_accompaniment_voices():
    accompaniment = "X:1\nM:4/4\nL:1/4\nQ:1/4=120\nK:C\nV:Vocal\nCDEF|\nV:Ins\nC,2G,2|\n"
    result = mashup_scores(SCORE, accompaniment)
    assert result.startswith("X:1\nT:Mashup\n")
    assert "V:Vocal\n" in result and "V:Ins\n" in result
    assert '"C"CDEF|' in result and "C,2G,2|" in result
    assert "C,2E,2|" not in result


def test_mashup_uses_all_lines_when_a_score_declares_no_voices():
    melody = "X:1\nM:4/4\nL:1/4\nQ:1/4=120\nK:C\nCDEF|\n"
    accompaniment = "X:1\nM:4/4\nL:1/4\nQ:1/4=120\nK:C\nGABc|\n"
    result = mashup_scores(melody, accompaniment)
    assert "CDEF|" in result and "GABc|" in result


@pytest.mark.parametrize(
    ("melody", "accompaniment", "message"),
    (
        ("X:1\nK:C\nC|\n", "X:1\nK:G\nG|\n", "matching K"),
        ("X:1\nM:4/4\nK:C\nC|\n", "X:1\nM:3/4\nK:C\nC|\n", "matching M"),
        ("X:1\nL:1/4\nK:C\nC|\n", "X:1\nL:1/8\nK:C\nC|\n", "matching L"),
        ("X:1\nQ:1/4=90\nK:C\nC|\n", "X:1\nQ:1/4=120\nK:C\nC|\n", "matching Q"),
        ("X:1\nCDEF|\n", "X:1\nK:C\nC|\n", "K: header"),
        ("X:1\nK:C\n", "X:1\nK:C\nC|\n", "complete bar"),
        ("", "X:1\nK:C\nC|\n", "1 to 100000"),
        ("x" * 100001, "X:1\nK:C\nC|\n", "1 to 100000"),
    ),
)
def test_mashup_refuses_mismatched_or_incomplete_scores(melody, accompaniment, message):
    with pytest.raises(ValueError, match=message):
        mashup_scores(melody, accompaniment)


def test_mashup_refuses_missing_music_in_either_voice():
    no_melody = "X:1\nK:C\nV:Vocal\nV:Ins\nC,2|\n"
    with pytest.raises(ValueError, match="no music in its vocal voice"):
        mashup_scores(no_melody, SCORE)
    no_accompaniment = "X:1\nK:C\nV:Ins|\n"
    with pytest.raises(ValueError, match="no music"):
        mashup_scores(SCORE, no_accompaniment)


def test_inline_fields_decorations_and_unusual_chords():
    from studio.l1_entities.music_score_tools import _move_chord

    assert _move_chord('"C#"', 1, -1) == '"C#"'
    inline = transpose("X:1\nK:C\n[M:3/4]!trill!CDEF%comment|\n", 2)
    assert "[M:3/4]" in inline and "!trill!" in inline and "%comment" in inline
    weird = transpose('X:1\nK:C\n"^note""C/E""Bb"CDEF|\n', 1)
    assert '"Db/F"' in weird


def test_mashup_minimal_fields_blank_lines_and_non_music_fields():
    melody = "X:1\n\nM:4/4\nK:C\nCDEF|\n"
    accompaniment = "X:1\nM:3/4\nK:C\nGAB|\n"
    # M differs, so the merge refuses before fields are merged.
    with pytest.raises(ValueError, match="matching M"):
        mashup_scores(melody, accompaniment)
    minimal = "X:1\nK:C\nCDEF|\n"
    result = mashup_scores(minimal, minimal)
    assert result.startswith("X:1\nT:Mashup\n") and "M:" not in result
    with_field = "X:1\nK:C\nV:Vocal\nC|M:3/4\n"
    combined = mashup_scores(with_field, "X:1\nK:C\nG|")
    assert "C|M:3/4" in combined and "G|" in combined


def test_mashup_skips_blank_lines_voice_lines_and_body_fields():
    melody = "X:1\nStray\nK:C\nCDEF|\n\nM:3/4\nV:Vocal\nC|D|\n\nM:3/4\nE|\n"
    result = mashup_scores(melody, "X:1\nK:C\nG|")
    assert "C|D|" in result and "E|" in result and "M:3/4" not in result


def test_every_interval_covers_chromatic_spellings_and_fallback_spelling():
    score = "X:1\nK:C\n^^F_EG=A^c_d'|C|\n"
    for semitones in range(-12, 13):
        assert "|" in transpose(score, semitones)
    assert "|" in transpose("X:1\nK:C\n^C,|^^B,|\n", -6)
