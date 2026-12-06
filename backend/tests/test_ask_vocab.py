"""Ask vocabulary stays general procurement English (overfit audit): see app/rag/vocab.py docstring."""
from app.rag.vocab import COMMON_CAPITALISED, GENERIC_QUESTION_WORDS, normalise_question


def test_nationality_adjectives_are_not_exempt_from_the_entity_guard():
    assert not {"german", "chinese", "european", "american", "british", "swiss"} & COMMON_CAPITALISED


def test_currency_and_tax_words_are_ordinary_capitalised_vocabulary():
    assert {"indian", "euro", "dollar", "rupee", "gst"} <= COMMON_CAPITALISED


def test_generic_words_are_question_vocabulary_not_subject_nouns():
    assert {"cheapest", "vendors", "bids", "delivery"} - GENERIC_QUESTION_WORDS == {"delivery"}
    assert not {"transformer", "switchgear", "freight", "warranty", "gst"} & GENERIC_QUESTION_WORDS


def test_standard_procurement_synonyms_are_normalised():
    assert "delivery period" in normalise_question("What is the lead time?")
    assert "factory acceptance test" in normalise_question("Is FAT included?")
    assert "bids" in normalise_question("How many tenders came in?")
