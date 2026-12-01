"""Named groups of stock symbols (universes) for the market scanner.

Edit UNIVERSES to add, remove, or change groups. The symbol lists below are
starting examples, not recommendations.
"""

UNIVERSES: dict[str, tuple[str, ...]] = {
    "tech_leaders": ("AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA"),
    "banks": ("JPM", "BAC", "WFC", "C", "GS", "MS"),
    "energy": ("XOM", "CVX", "COP", "SLB", "EOG"),
    "health_care": ("JNJ", "UNH", "PFE", "MRK", "ABBV", "LLY"),
    "index_etfs": ("SPY", "QQQ", "DIA", "IWM"),
}


def _normalize_name(name: str) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Universe name cannot be empty")

    return name.strip().lower().replace("-", "_").replace(" ", "_")


def list_universes() -> list[str]:
    """Return the available universe names in alphabetical order."""
    return sorted(UNIVERSES)


def get_universe(name: str) -> list[str]:
    """Return a copy of the symbols in the named universe.

    Names are not case-sensitive, and spaces or hyphens count as underscores.
    Raises ValueError if the name is empty or unknown.
    """
    key = _normalize_name(name)

    if key not in UNIVERSES:
        available = ", ".join(list_universes())
        raise ValueError(
            f"Unknown universe: {name!r}. Available universes: {available}"
        )

    return list(UNIVERSES[key])


def combine_universes(names: list[str]) -> list[str]:
    """Return the symbols from several universes with duplicates removed.

    The order of first appearance is kept.
    """
    combined: list[str] = []
    seen: set[str] = set()

    for name in names:
        for symbol in get_universe(name):
            if symbol not in seen:
                seen.add(symbol)
                combined.append(symbol)

    return combined
