from ofinder.extract import claim_strength, extract, lexicon_matches
from ofinder.taxonomy import Attribute, Taxonomy

TAXONOMY = Taxonomy(
    category_slug="t",
    category_name="Test",
    attributes=[
        Attribute("drainage-hole", "Drainage hole", "feature", ["drainage hole", "drainage"]),
        Attribute("self-watering", "Self-watering", "feature", ["self watering"]),
    ],
)


def test_matches_terms_on_word_boundaries():
    assert [m.attribute_slug for m in lexicon_matches(TAXONOMY, "pot with drainage hole")] == [
        "drainage-hole"
    ]
    # 'self watering' must not match inside another word
    assert lexicon_matches(TAXONOMY, "selfwateringpot") == []


def test_hyphenated_and_adjacent_words_do_not_match():
    assert lexicon_matches(TAXONOMY, "anti-drainage-system pot") == []


def test_counts_repeat_hits():
    (match,) = lexicon_matches(TAXONOMY, "drainage hole and a second drainage hole")
    assert match.hits == 2


def test_unmapped_phrases_are_reported():
    result = extract(TAXONOMY, ["ceramic pot with drainage", "pastel pink pot"])
    assert result.unmapped == ["pastel pink pot"]
    assert result.matches["ceramic pot with drainage"][0].extractor == "lexicon"


def test_llm_is_not_called_unless_requested(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("llm_extract must not run without use_llm=True")

    monkeypatch.setattr("ofinder.extract.llm_extract", boom)
    extract(TAXONOMY, ["something unmappable"])


def test_title_claims_outrank_bullet_claims():
    assert claim_strength("title", 1) > claim_strength("bullets", 1)
    assert claim_strength("bullets", 10) <= 1.0
