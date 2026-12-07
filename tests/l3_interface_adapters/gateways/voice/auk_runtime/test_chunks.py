import pytest

from studio.l3_interface_adapters.gateways.voice.auk_runtime.chunks import (
    CUDA_CHUNK_SECONDS,
    MIN_SECONDS,
    MLX_CHUNK_SECONDS,
    chunk_text,
    estimate_seconds,
)


def test_the_length_counts_han_characters_and_words_at_their_own_rates():
    assert estimate_seconds("大家好" * 53) == pytest.approx(30.0)
    assert estimate_seconds(" ".join(["word"] * 27)) == pytest.approx(10.0)


def test_a_mixed_text_adds_both_rates():
    chinese = "大家好，" * 53  # noqa: RUF001
    assert estimate_seconds(chinese + " ".join(["word"] * 27)) == pytest.approx(40.0)


def test_a_text_too_short_to_measure_still_gets_the_shortest_window():
    assert estimate_seconds("!") == MIN_SECONDS


def test_a_short_text_is_one_chunk():
    assert chunk_text("Hello there. How are you?", CUDA_CHUNK_SECONDS) == ["Hello there. How are you?"]


def test_sentences_group_into_chunks_that_each_fit_one_call():
    sentence = " ".join(["word"] * 20) + "."  # about 7.4 seconds
    chunks = chunk_text(" ".join([sentence] * 6), CUDA_CHUNK_SECONDS)
    assert len(chunks) == 2
    assert all(estimate_seconds(chunk) <= CUDA_CHUNK_SECONDS for chunk in chunks)
    assert chunks[0] == " ".join([sentence] * 3)


def test_chinese_sentences_join_without_a_space():
    sentence = "今天天氣很好。"
    assert chunk_text(sentence * 2, CUDA_CHUNK_SECONDS) == ["今天天氣很好。今天天氣很好。"]


def test_a_sentence_too_long_for_one_call_splits_at_its_clauses():
    clause = "一二三四五六七八九十" * 5 + "，"  # noqa: RUF001
    chunks = chunk_text(clause * 6 + "。", CUDA_CHUNK_SECONDS)
    assert len(chunks) > 1
    assert all(estimate_seconds(chunk) <= CUDA_CHUNK_SECONDS for chunk in chunks)
    assert "".join(chunks) == clause * 6 + "。"


def test_blank_lines_and_trailing_space_leave_no_empty_chunk():
    assert chunk_text("First line.\n\n\nSecond line.   ", CUDA_CHUNK_SECONDS) == ["First line. Second line."]


def test_a_short_sentence_gets_a_window_that_does_not_cut_its_last_word():
    # "今天天氣很好" at 5.3 characters a second is 1.13 s, and a 1.14 s window lost the last character in 3 of 8 runs.
    assert estimate_seconds("今天天氣很好。") >= 1.5


def test_the_mac_length_splits_what_the_cuda_length_keeps_in_one_call():
    sentence = " ".join(["word"] * 20) + "."  # about 7.4 seconds
    text = " ".join([sentence] * 3)
    assert len(chunk_text(text, CUDA_CHUNK_SECONDS)) == 1
    chunks = chunk_text(text, MLX_CHUNK_SECONDS)
    assert len(chunks) == 3
    assert all(estimate_seconds(chunk) <= MLX_CHUNK_SECONDS for chunk in chunks)


ANNOUNCEMENT = (
    "The next train to the harbour leaves from platform three in ten minutes. Please keep your ticket ready "
    "and stand behind the yellow line. Passengers for the airport should change at the central station, where "
    "the express runs every quarter hour. The café on the upper level is open until midnight, and the lifts are "
    "next to the north stairs. If you need help with luggage, please ask a member of staff in a blue jacket. "
    "Thank you for travelling with us today, and have a safe journey home."
)


def test_a_chunk_is_measured_with_the_space_it_is_joined_with():
    # Measured without the space, "minutes.Please" read as one word, and at 15-second chunks this
    # script's first chunk held three sentences and 15.19 seconds. 15 s is the length that shows it.
    chunk_seconds = 15.0
    chunks = chunk_text(ANNOUNCEMENT, chunk_seconds)
    assert [round(estimate_seconds(chunk), 2) for chunk in chunks] == [8.89, 13.33, 10.74]
    assert chunks[0].endswith("behind the yellow line.")
    assert chunks[1].endswith("open until midnight, and the lifts are next to the north stairs.")
    assert " ".join(chunks) == ANNOUNCEMENT
    assert all(estimate_seconds(chunk) <= chunk_seconds for chunk in chunks)


def test_the_mac_chunk_splits_the_announcement_at_its_sentences():
    chunks = chunk_text(ANNOUNCEMENT, MLX_CHUNK_SECONDS)
    assert [round(estimate_seconds(chunk), 2) for chunk in chunks] == [8.89, 6.3, 7.04, 10.74]
    assert " ".join(chunks) == ANNOUNCEMENT


def test_a_sentence_with_no_clause_marks_splits_at_its_words():
    # 81 words, about 30 seconds, with no comma or colon: before, it made one call past 25 seconds.
    sentence = " ".join(["word"] * 81) + "."
    chunks = chunk_text(sentence, CUDA_CHUNK_SECONDS)
    assert len(chunks) == 2
    assert all(estimate_seconds(chunk) <= CUDA_CHUNK_SECONDS for chunk in chunks)
    assert " ".join(chunks) == sentence


def test_han_text_with_no_marks_splits_between_characters():
    sentence = "一二三四五六七八九十" * 16 + "。"  # 160 characters, about 30 seconds
    chunks = chunk_text(sentence, CUDA_CHUNK_SECONDS)
    assert len(chunks) == 2
    assert all(estimate_seconds(chunk) <= CUDA_CHUNK_SECONDS for chunk in chunks)
    assert "".join(chunks) == sentence


def test_mixed_text_with_no_marks_keeps_each_word_whole():
    sentence = ("今天用 iPhone 拍照" * 30).strip()
    chunks = chunk_text(sentence, MLX_CHUNK_SECONDS)
    assert len(chunks) > 1
    assert all(estimate_seconds(chunk) <= MLX_CHUNK_SECONDS for chunk in chunks)
    assert all("iPhone" in chunk or "iPh" not in chunk for chunk in chunks)
    assert " ".join(chunks).replace(" ", "") == sentence.replace(" ", "")


def test_a_clause_still_too_long_splits_at_its_words():
    clause = " ".join(["word"] * 81)
    chunks = chunk_text(f"Short start, {clause}.", CUDA_CHUNK_SECONDS)
    assert all(estimate_seconds(chunk) <= CUDA_CHUNK_SECONDS for chunk in chunks)
    assert " ".join(chunks) == f"Short start, {clause}."


def test_a_word_split_keeps_the_marks_that_cling_to_a_word():
    sentence = " ".join(["(word)"] * 81) + "."
    chunks = chunk_text(sentence, CUDA_CHUNK_SECONDS)
    assert len(chunks) == 2
    assert all(chunk.count("(") == chunk.count(")") for chunk in chunks)


def test_a_short_clause_packs_with_the_first_words_of_a_long_one():
    # A lone "Hi," would be a 1.5 s call of its own, under the shortest call the fits start from.
    sentence = "Hi, " + " ".join(["word"] * 81) + "."
    chunks = chunk_text(sentence, CUDA_CHUNK_SECONDS)
    assert len(chunks) == 2
    assert chunks[0].startswith("Hi, word word")
    assert all(estimate_seconds(chunk) <= CUDA_CHUNK_SECONDS for chunk in chunks)
    assert " ".join(chunks) == sentence


def test_a_word_split_keeps_the_spaces_of_the_text():
    sentence = ("今天用 iPhone 拍照，" * 2 + "(word) " * 81).strip() + "。"  # noqa: RUF001
    chunks = chunk_text(sentence, CUDA_CHUNK_SECONDS)
    assert len(chunks) > 1
    assert " ".join(chunks) == sentence
