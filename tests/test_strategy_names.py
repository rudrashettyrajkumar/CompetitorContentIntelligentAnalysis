import pytest

from app.strategy.generator import _human, _short_name, _titleize


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            " fastest time-to-value in the category (days, not quarters).",
            "Fastest time-to-value in the category",
        ),
        ("strong analytics layer — every automation is measurable", "Strong analytics layer"),
        (
            "opinionated templates built from real customer workflows",
            "Opinionated templates built from real customer…",
        ),
    ],
)
def test_pillar_names_are_never_cut_inside_a_word(text, expected):
    assert _short_name(text) == expected


def test_topics_read_as_text():
    assert _human("ai") == "AI"
    assert _titleize("industry_4_0") == "Industry 4.0"
    assert _titleize("digital_marketing") == "Digital Marketing"
