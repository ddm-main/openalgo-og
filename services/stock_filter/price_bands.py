"""How far NSE lets each share move in a day, from its own list of price bands.

At its limit a share has buyers and no sellers, or the other way round, so an
order may never fill and an open trade may not close.
"""

from __future__ import annotations

import csv
import io
import math
import threading
from datetime import datetime, timedelta

from database import stock_filter_db as store
from services.stock_filter.clock import now_ist, stored
from services.stock_filter.nse_daily import NseDataError, download
from utils.logging import get_logger

logger = get_logger(__name__)

FILE_URL = "https://nsearchives.nseindia.com/content/equities/sec_list.csv"
#: The file lists over 2,000 shares; far fewer means it was cut short.
_FEWEST = 1000
_RETRY_AFTER = timedelta(minutes=30)


_lock = threading.Lock()
_tried: datetime | None = None


def parse(content: bytes) -> dict[str, float | None]:
    """Each EQ share's band in percent, or None for one without a band.

    Raises:
        NseDataError: When the file is not in the layout known.
    """
    bands: dict[str, float | None] = {}
    try:
        for row in csv.DictReader(io.StringIO(content.decode("latin-1"), newline="")):
            if row["Series"].strip() != "EQ":
                continue
            band = row["Band"].strip()
            bands[row["Symbol"].strip()] = None if band == "No Band" else float(band)
    except (KeyError, ValueError, AttributeError, csv.Error) as error:
        raise NseDataError("NSE's list of price limits has changed its layout.") from error
    if len(bands) < _FEWEST:
        raise NseDataError("NSE's list of price limits is incomplete, so it was not used.")
    return bands


def _may_try(now: datetime) -> bool:
    """Whether to ask NSE now. One caller at a time, and not again right after a failure."""
    global _tried
    with _lock:
        if _tried is not None and now - _tried < _RETRY_AFTER:
            return False
        _tried = now
        return True


def is_old(now: datetime) -> bool:
    """Whether the bands saved are not today's."""
    saved_at = store.bands_saved_at()
    return saved_at is None or saved_at.date() < now.date()


def current() -> dict[str, float]:
    """Each share's band in percent, infinity for one without a limit.

    The last ones saved when NSE cannot be reached, and empty when none ever were.
    """
    now = now_ist()
    if is_old(now) and _may_try(now):
        try:
            store.save_bands(parse(download(FILE_URL, now.date())), stored(now))
        except NseDataError as error:
            logger.warning("Today's price limits were not loaded: %s", error)
    return {
        symbol: math.inf if percent is None else percent
        for symbol, percent in store.price_bands().items()
    }


__all__ = ["current", "is_old", "parse"]
