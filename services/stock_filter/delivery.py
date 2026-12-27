"""NSE's delivery file: how much of each share's volume was taken home that day.

The daily zip leaves delivery out, so it comes from a second file, read on
24 December 2026. A share in a series that is delivery only shows ``-``.
"""

from __future__ import annotations

import csv
import io
import math
import time
from collections.abc import Iterable
from datetime import date, datetime

from database import stock_filter_db as store
from services.stock_filter.nse_daily import NotPublished, NseDataError, download, long_date
from utils.logging import get_logger

logger = get_logger(__name__)

FILE_URL = "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{day:%d%m%Y}.csv"

#: The newest days kept ready: this morning's scan, and a try on the day before.
DAYS_READY = 2

_MIN_SHARES = 1000
_WHOLE = 100
_PAUSE_BETWEEN_FILES = 0.5


def parse_file(content: bytes, day: date) -> dict[str, float]:
    """Each EQ share's delivery percentage.

    Raises:
        NseDataError: When the file is not that day's, or not in the layout known.
    """
    found: dict[str, float] = {}
    try:
        rows = csv.reader(io.StringIO(content.decode("latin-1")))
        header = [name.strip() for name in next(rows, [])]
        for values in filter(None, rows):
            row = dict(zip(header, (value.strip() for value in values), strict=False))
            if row["SERIES"] != "EQ":
                continue
            if datetime.strptime(row["DATE1"], "%d-%b-%Y").date() != day:
                raise NseDataError(
                    f"NSE's delivery file for {long_date(day)} holds another day's figures, so it "
                    "was not used."
                )
            if row["DELIV_PER"] == "-":
                continue
            percent = float(row["DELIV_PER"])
            if math.isfinite(percent) and 0 <= percent <= _WHOLE:
                found[row["SYMBOL"]] = percent
    except (KeyError, ValueError, csv.Error) as error:
        logger.exception("NSE delivery file for %s could not be read", day)
        raise NseDataError(
            f"NSE's delivery file for {long_date(day)} could not be read, so it was not used."
        ) from error
    if len(found) < _MIN_SHARES:
        raise NseDataError(
            f"NSE's delivery file for {long_date(day)} is incomplete, so it was not used."
        )
    return found


def missing(days: Iterable[date]) -> list[date]:
    have = store.delivery_dates()
    return [day for day in dict.fromkeys(days) if day not in have]


def load(days: Iterable[date]) -> int:
    """Download the delivery file of each day that has none. Returns how many.

    Raises:
        NseDataError: When one is not out yet or cannot be used; earlier ones are kept.
    """
    wanted = missing(days)
    for number, day in enumerate(wanted):
        if number:
            time.sleep(_PAUSE_BETWEEN_FILES)
        try:
            content = download(FILE_URL.format(day=day), day)
        except NotPublished as error:
            raise NotPublished(
                f"NSE has not published the delivery file for {long_date(day)} yet."
            ) from error
        store.save_deliveries(day, parse_file(content, day))
    return len(wanted)


def newest_days(loaded: dict[date, int]) -> list[date]:
    """The newest days with prices, which should have delivery figures too."""
    return sorted((day for day, shares in loaded.items() if shares > 0), reverse=True)[:DAYS_READY]
