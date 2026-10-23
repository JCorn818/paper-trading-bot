
import yfinance as yf


def search_stocks(query: str, max_results: int = 20) -> list[dict[str, str]]:
    """Search Yahoo Finance for stocks and ETFs by name or ticker."""

    cleaned_query = query.strip()

    if not cleaned_query:
        raise ValueError("Enter a company name or ticker symbol")

    if max_results < 1:
        raise ValueError("max_results must be at least 1")

    search_results = yf.Search(
        cleaned_query,
        max_results=max_results,
    )

    matches = []
    seen_symbols = set()

    for item in search_results.quotes:
        symbol = item.get("symbol")
        quote_type = item.get("quoteType")

        if not symbol or quote_type not in {"EQUITY", "ETF"}:
            continue

        symbol = symbol.upper()

        if symbol in seen_symbols:
            continue

        name = item.get("shortname") or item.get("longname") or symbol

        matches.append({
            "symbol": symbol,
            "name": name,
            "type": quote_type,
        })
        seen_symbols.add(symbol)

    if not matches:
        raise ValueError(
            f"No stock or ETF matches found for '{cleaned_query}'"
        )

    return matches