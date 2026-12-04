"""Summary rules: word caps, quotation marks, verbatim spans and trimming (PROTOCOL §17.7)."""

from __future__ import annotations

from app.services.federation.summary import (
    has_quotation_marks,
    summary_language,
    trim_to_words,
    verbatim_overlap,
    word_cap,
)


def test_the_word_cap_is_never_above_150_or_a_quarter_of_the_document() -> None:
    assert word_cap("word " * 1000) == 150
    assert word_cap("word " * 40) == 10
    assert word_cap("") == 0


def test_quotation_marks_are_detected_in_every_supported_style() -> None:
    assert has_quotation_marks('He said "no".')
    assert has_quotation_marks("Er sagte „nein“.")
    assert has_quotation_marks("Elle a dit « non ».")
    assert not has_quotation_marks("He said no.")


def test_a_verbatim_span_longer_than_twenty_five_characters_is_a_violation() -> None:
    source = "The council approved the budget on Tuesday after a long debate."
    copied = "The council approved the budget on Tuesday."
    assert verbatim_overlap(copied, source)
    paraphrased = "Lawmakers passed the spending plan after a long debate."
    assert not verbatim_overlap(paraphrased, source)


def test_an_over_long_summary_is_trimmed_at_a_sentence_boundary() -> None:
    text = "First sentence. Second sentence. Third sentence."
    assert trim_to_words(text, 3) == "First sentence."
    assert trim_to_words("one two three four", 2) == "one two"


def test_summary_language_falls_back_to_english_outside_the_supported_set() -> None:
    assert summary_language("de", ["en", "de"]) == "de"
    assert summary_language("it", ["en", "de"]) == "en"
