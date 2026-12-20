"""The list of US-listed stocks, from the exchange's own free symbol files.

Downloads Nasdaq's nasdaqlisted.txt (Nasdaq-listed) and otherlisted.txt
(NYSE, NYSE American, Cboe and others), drops test issues, warrants, rights,
units, preferreds, notes and bankrupt/delinquent companies, and caches the
result for a day.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import tempfile
import urllib.request

from bot.fileutil import replace_file

NASDAQ_URLS = (
    "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt",
    "http://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt",
)
OTHER_URLS = (
    "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt",
    "http://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt",
)

PLAIN_SYMBOL = re.compile(r"^[A-Z]{1,5}$")
EXCLUDED_NAME = re.compile(
    r"\b(warrants?|rights?|units?|preferred|notes?|debentures?|subordinated)\b|%",
    re.IGNORECASE,
)


class SymbolDirectoryError(Exception):
    """The stock list could not be downloaded and no cached copy exists."""


@dataclass(frozen=True)
class ListedSymbol:
    symbol: str
    name: str
    exchange: str
    etf: bool


def _rows(text: str) -> list[dict[str, str]]:
    lines = [line for line in text.splitlines() if line.strip()]

    if not lines:
        return []

    header = [column.strip() for column in lines[0].split("|")]
    rows = []

    for line in lines[1:]:
        if line.startswith("File Creation Time"):
            continue

        values = line.split("|")

        if len(values) < len(header):
            continue

        rows.append(dict(zip(header, (value.strip() for value in values))))

    return rows


def _keep(symbol: str, name: str) -> bool:
    return bool(PLAIN_SYMBOL.match(symbol)) and not EXCLUDED_NAME.search(name)


def parse_nasdaq_listed(text: str) -> list[ListedSymbol]:
    symbols = []

    for row in _rows(text):
        symbol = row.get("Symbol", "").upper()
        name = row.get("Security Name", "")

        if row.get("Test Issue", "N") == "Y":
            continue

        if row.get("Financial Status", "N") not in ("N", ""):
            continue  # deficient, delinquent or bankrupt

        if not _keep(symbol, name):
            continue

        symbols.append(
            ListedSymbol(symbol, name, "NASDAQ", row.get("ETF", "N") == "Y")
        )

    return symbols


def parse_other_listed(text: str) -> list[ListedSymbol]:
    symbols = []

    for row in _rows(text):
        symbol = row.get("ACT Symbol", row.get("NASDAQ Symbol", "")).upper()
        name = row.get("Security Name", "")

        if row.get("Test Issue", "N") == "Y":
            continue

        if not _keep(symbol, name):
            continue

        symbols.append(
            ListedSymbol(
                symbol, name, row.get("Exchange", ""), row.get("ETF", "N") == "Y"
            )
        )

    return symbols


def fetch_text(url: str, timeout: float = 30.0) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "paper-trading-bot/1.0"})

    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


def _download(urls: tuple[str, ...], fetcher: Callable[[str], str]) -> str:
    last_error: Exception | None = None

    for url in urls:
        try:
            return fetcher(url)
        except Exception as exc:
            last_error = exc

    raise SymbolDirectoryError(f"Could not download {urls[0]}: {last_error}")


def _write_cache(path: Path, symbols: list[ListedSymbol], fetched_at: datetime) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "fetched_at": fetched_at.isoformat(),
        "symbols": [asdict(symbol) for symbol in symbols],
    }
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=path.name + ".",
        suffix=".tmp", delete=False,
    )

    try:
        with handle:
            json.dump(payload, handle)

        replace_file(handle.name, path)
    except BaseException:
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise


def _read_cache(path: Path) -> tuple[datetime, list[ListedSymbol]] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        fetched_at = datetime.fromisoformat(data["fetched_at"])
        symbols = [ListedSymbol(**item) for item in data["symbols"]]
    except (OSError, ValueError, KeyError, TypeError):
        return None

    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=timezone.utc)

    return fetched_at, symbols


def load_symbols(
    cache_path: str | Path,
    include_etfs: bool = False,
    max_age_hours: float = 24.0,
    fetcher: Callable[[str], str] | None = None,
    now: datetime | None = None,
) -> list[ListedSymbol]:
    """Return the tradable US stock list, using a cache refreshed daily.

    If the download fails, an older cached copy is used rather than nothing.
    """
    path = Path(cache_path)
    moment = now or datetime.now(timezone.utc)
    cached = _read_cache(path)

    if cached and moment - cached[0] < timedelta(hours=max_age_hours):
        symbols = cached[1]
    else:
        try:
            get = fetcher or fetch_text
            parsed = parse_nasdaq_listed(_download(NASDAQ_URLS, get))
            parsed += parse_other_listed(_download(OTHER_URLS, get))

            if len(parsed) < 100:
                raise SymbolDirectoryError("Downloaded stock list looks too small")

            unique = {symbol.symbol: symbol for symbol in parsed}
            symbols = sorted(unique.values(), key=lambda item: item.symbol)
            _write_cache(path, symbols, moment)
        except SymbolDirectoryError:
            if cached is None:
                raise

            symbols = cached[1]

    return [symbol for symbol in symbols if include_etfs or not symbol.etf]
