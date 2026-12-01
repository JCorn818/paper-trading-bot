import pytest

from config.universes import (
    UNIVERSES,
    combine_universes,
    get_universe,
    list_universes,
)


def test_list_universes_is_sorted_and_matches_config():
    names = list_universes()

    assert names == sorted(UNIVERSES)
    assert "tech_leaders" in names


def test_get_universe_returns_symbols():
    assert get_universe("tech_leaders") == list(UNIVERSES["tech_leaders"])


def test_get_universe_is_not_case_sensitive():
    assert get_universe("TECH_LEADERS") == get_universe("tech_leaders")


def test_get_universe_treats_spaces_and_hyphens_as_underscores():
    expected = get_universe("tech_leaders")

    assert get_universe("  Tech Leaders ") == expected
    assert get_universe("tech-leaders") == expected


def test_get_universe_returns_a_copy():
    symbols = get_universe("banks")
    symbols.append("FAKE")

    assert "FAKE" not in get_universe("banks")


def test_get_universe_rejects_unknown_name():
    with pytest.raises(ValueError, match="Unknown universe"):
        get_universe("not_a_real_universe")


def test_unknown_universe_error_lists_available_names():
    with pytest.raises(ValueError, match="banks"):
        get_universe("nope")


@pytest.mark.parametrize("name", ["", "   ", None, 123])
def test_get_universe_rejects_empty_or_invalid_names(name):
    with pytest.raises(ValueError, match="cannot be empty"):
        get_universe(name)


def test_combine_universes_removes_duplicates_and_keeps_order(monkeypatch):
    monkeypatch.setattr(
        "config.universes.UNIVERSES",
        {"one": ("AAA", "BBB"), "two": ("BBB", "CCC")},
    )

    assert combine_universes(["one", "two"]) == ["AAA", "BBB", "CCC"]


def test_combine_universes_rejects_unknown_name():
    with pytest.raises(ValueError, match="Unknown universe"):
        combine_universes(["banks", "nope"])


def test_combine_universes_with_no_names_is_empty():
    assert combine_universes([]) == []


def test_every_universe_has_clean_unique_uppercase_symbols():
    assert UNIVERSES

    for name, symbols in UNIVERSES.items():
        assert name == name.lower()
        assert len(symbols) > 0
        assert len(symbols) == len(set(symbols))

        for symbol in symbols:
            assert symbol == symbol.strip().upper()
            assert symbol
