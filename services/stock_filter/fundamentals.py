"""Company figures such as P/E, from a CSV file the trader uploads. No I/O.

NSE's daily files hold none and brokers send none, so they come from whatever
screener the trader exports from. Every column of numbers is kept as it is named.
"""

from __future__ import annotations

import csv
import io
import math
import re
from typing import Any

#: Uploaded text is refused past this many characters.
MOST_TEXT = 5_000_000
MOST_COLUMNS = 40
MOST_STOCKS = 10_000
_LONGEST_NAME = 60

#: Header names that hold NSE's symbol, compared without spaces, case or punctuation.
_SYMBOL_NAMES = ("nsecode", "nsesymbol", "symbol", "ticker", "tradingsymbol", "stocksymbol")
_PE_NAMES = ("pe", "peratio", "pettm", "pettmratio", "ttmpe", "pricetoearning", "pricetoearnings")

_SYMBOL = re.compile(r"\A[A-Z0-9&\-_.]{1,32}\Z")


class FileRefused(ValueError):
    """The file cannot be used; the message is written for the trader."""


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _number(text: str) -> float | None:
    cleaned = text.strip().replace(",", "").rstrip("%").strip()
    try:
        value = float(cleaned)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _symbol(text: str) -> str | None:
    symbol = text.strip().upper().removeprefix("NSE:").removesuffix("-EQ").removesuffix(".NS")
    return symbol if _SYMBOL.match(symbol) else None


def parse_file(text: Any) -> dict[str, dict[str, float]]:
    """Each stock's numbers, by column name.

    Raises:
        FileRefused: Saying what is wrong with the file.
    """
    if not isinstance(text, str) or not text.strip():
        raise FileRefused("The file is empty.")
    if len(text) > MOST_TEXT:
        raise FileRefused("The file is too large. Export fewer columns.")
    try:
        rows = csv.reader(io.StringIO(text.lstrip("\ufeff")))
        header = [name.strip()[:_LONGEST_NAME] for name in next(rows)]
        lines = list(rows)
    except csv.Error as error:
        raise FileRefused("The file could not be read. Save it as CSV and try again.") from error
    at = next((i for i, name in enumerate(header) if _plain(name) in _SYMBOL_NAMES), None)
    if at is None:
        raise FileRefused("The file needs a column called NSE Code or Symbol.")
    found: dict[str, dict[str, float]] = {}
    for line in lines:
        symbol = _symbol(line[at]) if at < len(line) else None
        if symbol is None:
            continue
        numbers = {
            name: number
            for i, (name, text_value) in enumerate(zip(header, line, strict=False))
            if i != at and name and (number := _number(text_value)) is not None
        }
        found[symbol] = dict(list(numbers.items())[:MOST_COLUMNS])
    if not any(found.values()):
        raise FileRefused("No stock with numbers was found in the file.")
    if len(found) > MOST_STOCKS:
        raise FileRefused("The file has too many stocks.")
    return found


def pe_of(values: dict[str, float]) -> float | None:
    """The P/E among a stock's numbers, or None when it has none or makes a loss."""
    found = next((value for name, value in values.items() if _plain(name) in _PE_NAMES), None)
    return found if found is not None and found > 0 else None
