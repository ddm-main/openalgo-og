"""NSE's end-of-day file: market cap, volume and the 52-week range of every share.

NSE publishes one zip each trading evening. ``pdDDMMYYYY.csv`` in it holds
prices and volume, ``mcapDDMMYYYY.csv`` market cap and ``bcDDMMYYYY.csv`` the
coming splits, bonuses and dividends; all were read on 26 December 2026.

NSE does not adjust the previous close, past volume or the 52-week range for a
split or bonus (SBCL's 2:1 bonus on 24 December read as a 67% fall), so a share
is left out while one falls inside the days it is judged on.
"""

from __future__ import annotations

import csv
import io
import math
import re
import time
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from datetime import time as clock_time
from typing import Any

import httpx

from database import stock_filter_db as store
from services.stock_filter.clock import stored
from services.stock_filter.filters import AVERAGE_DAYS, MIN_HISTORY_DAYS, DailyFigures
from services.stock_filter.fundamentals import pe_of
from utils.httpx_client import get_httpx_client
from utils.logging import get_logger
from utils.trading_calendar import is_trading_day, prev_trading_day

logger = get_logger(__name__)

FILE_URL = "https://nsearchives.nseindia.com/archives/equities/bhavcopy/pr/PR{day:%d%m%y}.zip"

#: A test on past data judges the newest day against the 30 before it.
DAYS_NEEDED = AVERAGE_DAYS + 1

#: The file is out by about 7 PM.
PUBLISHED_AFTER = clock_time(19, 0)

#: A real file is under 1 MB and opens to under 5 MB.
_MAX_ZIP_BYTES = 20_000_000
_MAX_CSV_BYTES = 50_000_000

#: NSE lists over 2,000 shares in this series, so far fewer means a broken file.
_MIN_SHARES = 1000

#: Purposes in NSE's list that change what one share is worth. Dividends are not here.
_RESCALES = re.compile(
    r"BONUS|SPLT|SPLIT|CONSOLID|DEMERG|RIGHT|ARRANGEMENT|AMALGAM|REDUCTION|SPIN", re.IGNORECASE
)

_PAUSE_BETWEEN_FILES = 0.5
_TIMEOUT_SECONDS = 30.0


class NseDataError(Exception):
    """NSE's figures cannot be used; the message is written for the trader."""


class NotPublished(NseDataError):
    """NSE has no file for that date."""


def long_date(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def _number(text: str) -> float | None:
    try:
        value = float(text.strip())
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _rows(archive: zipfile.ZipFile, prefix: str) -> Iterator[dict[str, str]]:
    """The rows of one CSV in the zip, keyed by header, with NSE's padding removed."""
    entry = next(
        (
            info
            for info in archive.infolist()
            if info.filename.lower().startswith(prefix) and info.filename.lower().endswith(".csv")
        ),
        None,
    )
    if entry is None or entry.file_size > _MAX_CSV_BYTES:
        raise NseDataError("NSE's daily file has changed its layout, so it was not used.")
    with archive.open(entry) as raw:
        for row in csv.DictReader(io.TextIOWrapper(raw, encoding="latin-1", newline="")):
            yield {
                key.strip(): value.strip()
                for key, value in row.items()
                if isinstance(key, str) and isinstance(value, str)
            }


def _market_caps(archive: zipfile.ZipFile, day: date) -> dict[str, float]:
    caps: dict[str, float] = {}
    for row in _rows(archive, "mcap"):
        if row["Series"] != "EQ":
            continue
        if datetime.strptime(row["Trade Date"], "%d %b %Y").date() != day:
            raise NseDataError(
                f"NSE's file for {long_date(day)} holds another day's figures, so it was not used."
            )
        cap = _number(row["Market Cap(Rs.)"])
        if cap is not None and cap > 0:
            caps[row["Symbol"]] = cap
    return caps


def _share(row: dict[str, str], market_cap: float) -> dict[str, Any] | None:
    """One share's figures, or None when its price or volume is missing."""
    prices = {
        "previous_close": _number(row["PREV_CL_PR"]),
        "open": _number(row["OPEN_PRICE"]),
        "close": _number(row["CLOSE_PRICE"]),
    }
    volume = _number(row["NET_TRDQTY"])
    value = _number(row["NET_TRDVAL"])
    if volume is None or value is None or not all(price and price > 0 for price in prices.values()):
        return None
    return {
        "symbol": row["SYMBOL"],
        "name": row["SECURITY"],
        **prices,
        "volume": int(volume),
        "traded_value": value,
        "high_52w": _number(row["HI_52_WK"]) or None,
        "low_52w": _number(row["LO_52_WK"]) or None,
        "market_cap": market_cap,
    }


def _price_changes(archive: zipfile.ZipFile) -> set[tuple[str, date, str]]:
    """Splits, bonuses and the like, as (symbol, first day at the new price, purpose)."""
    purposes: dict[tuple[str, date], str] = {}
    for row in _rows(archive, "bc"):
        if row["SERIES"] == "EQ" and row["EX_DT"] and _RESCALES.search(row["PURPOSE"]):
            purposes[row["SYMBOL"], date.fromisoformat(row["EX_DT"])] = row["PURPOSE"]
    return {(symbol, ex_date, purpose) for (symbol, ex_date), purpose in purposes.items()}


@dataclass(frozen=True, slots=True)
class DayFile:
    """What one daily zip holds."""

    shares: list[dict[str, Any]]
    price_changes: set[tuple[str, date, str]]
    #: Each share's high and low.
    ranges: dict[str, tuple[float, float]]


def parse_file(content: bytes, day: date) -> DayFile:
    """The company shares in one daily zip: the EQ series, funds left out by having no market cap.

    Raises:
        NseDataError: When the file is not that day's, or not in the layout known.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            caps = _market_caps(archive, day)
            price_changes = _price_changes(archive)
            shares: dict[str, dict[str, Any]] = {}
            ranges: dict[str, tuple[float, float]] = {}
            for row in _rows(archive, "pd"):
                if row["SERIES"] != "EQ" or row["SYMBOL"] not in caps:
                    continue
                share = _share(row, caps[row["SYMBOL"]])
                if share is not None:
                    shares[share["symbol"]] = share
                    high, low = _number(row["HIGH_PRICE"]), _number(row["LOW_PRICE"])
                    if high and low:
                        ranges[share["symbol"]] = (high, low)
    except (zipfile.BadZipFile, KeyError, ValueError, csv.Error) as error:
        logger.exception("NSE daily file for %s could not be read", day)
        raise NseDataError(
            f"NSE's file for {long_date(day)} could not be read, so it was not used."
        ) from error
    if len(shares) < _MIN_SHARES:
        raise NseDataError(f"NSE's file for {long_date(day)} is incomplete, so it was not used.")
    return DayFile(list(shares.values()), price_changes, ranges)


def fetch_file(day: date) -> bytes:
    """Download one day's zip."""
    return download(FILE_URL.format(day=day), day)


def download(url: str, day: date) -> bytes:
    """Download one of NSE's files for a day.

    Raises:
        NotPublished: NSE has no file for that date.
        NseDataError: NSE could not be reached or refused.
    """
    content = bytearray()
    try:
        with get_httpx_client().stream(
            "GET",
            url,
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=_TIMEOUT_SECONDS,
        ) as response:
            if response.status_code == 404:
                raise NotPublished(f"NSE has not published the file for {long_date(day)} yet.")
            response.raise_for_status()
            for chunk in response.iter_bytes():
                content += chunk
                if len(content) > _MAX_ZIP_BYTES:
                    raise NseDataError(
                        "NSE's daily file is far larger than usual, so it was not used."
                    )
    except httpx.HTTPError as error:
        logger.exception("NSE daily file for %s could not be downloaded", day)
        raise NseDataError(
            "NSE's website could not be reached. Check your internet connection, "
            "then press Load NSE data."
        ) from error
    return bytes(content)


def newest_expected(now: datetime) -> date:
    """The latest trading day whose file should be out."""
    today = now.date()
    if is_trading_day(today) and now.time() >= PUBLISHED_AFTER:
        return today
    return prev_trading_day(today)


def missing_dates(newest: date, loaded: dict[date, int], needed: int = DAYS_NEEDED) -> bool:
    """Whether any of the ``needed`` days, counting back from ``newest``, is not loaded."""
    try:
        sessions_back_from(newest, needed, loaded)
    except NseDataError:
        return True
    return False


def sessions_back_from(newest: date, count: int, loaded: dict[date, int]) -> list[date]:
    """The ``count`` trading days up to ``newest``, newest first, all of them loaded.

    Raises:
        NseDataError: Naming the first day that is missing.
    """
    days: list[date] = []
    day = newest
    while len(days) < count:
        if day not in loaded:
            raise NseDataError(
                f"NSE's figures for {long_date(day)} are not loaded yet. Press Load NSE data."
            )
        if loaded[day] > 0:
            days.append(day)
        day = prev_trading_day(day)
    return days


def load_missing(now: datetime, days: int = DAYS_NEEDED, ranged: int = 0) -> int:
    """Download every day a scan needs and does not have, newest first. Returns how many.

    Args:
        now: The time in IST.
        days: Trading days to hold.
        ranged: How many of the newest must also have their highs and lows.

    Raises:
        NseDataError: When a needed file is not out yet or cannot be used. Days
            stored before that are kept, so the next call carries on.
    """
    loaded = store.loaded_dates()
    day = newest_expected(now)
    have_range = store.ranged_dates() if ranged else set()
    held = fetched = 0
    while held < days:
        lacks_range = held < ranged and loaded.get(day, 0) > 0 and day not in have_range
        if day not in loaded or lacks_range:
            if fetched:
                time.sleep(_PAUSE_BETWEEN_FILES)
            try:
                file = parse_file(fetch_file(day), day)
            except NotPublished:
                # A later day is out, so NSE held no session on this one: a
                # closure the calendar did not know about.
                if held == 0:
                    raise
                file = DayFile([], set(), {})
            store.save_day(day, file.shares, stored(now), file.price_changes, file.ranges)
            loaded[day] = len(file.shares)
            fetched += 1
        if loaded[day] > 0:
            held += 1
        day = prev_trading_day(day)
    if fetched:
        store.drop_old_days()
        logger.info("Loaded %d NSE daily file(s)", fetched)
    return fetched


@dataclass(frozen=True, slots=True)
class DayBasis:
    """The figures a day is judged against, and that day's own rows when it is a past one."""

    figures: dict[str, DailyFigures]
    rows: list[Any]


@dataclass(frozen=True, slots=True)
class Back:
    """How many trading days the averages and the trend look back over."""

    average: int
    #: 0 when no filter asks how far a price has moved.
    trend: int = 0
    #: The day whose delivery figures count, when it is not the newest day averaged.
    delivered: date | None = None


def basis(
    newest: date, sessions: list[date], back: Back, fno: frozenset[str], judged: date
) -> DayBasis:
    """Figures from ``newest``'s file, with averages over ``sessions`` (newest first).

    A share whose price changed scale between the oldest session and ``judged``,
    the day being judged, is left out.
    """
    average_days = back.average
    rescaled = store.price_changes_between(sessions[-1], judged)
    averages = store.share_averages(sessions[:AVERAGE_DAYS])
    closes = store.share_averages(sessions[:average_days])
    then = store.closes_on(sessions[back.trend - 1]) if back.trend else {}
    # The last day known that morning, also when a past day is judged.
    delivered = store.deliveries_on(back.delivered or sessions[0])
    ratios = {symbol: pe_of(values) for symbol, values in store.fundamentals().items()}
    rows = [row for row in store.shares_on(newest) if row.symbol not in rescaled]
    figures: dict[str, DailyFigures] = {}
    for row in rows:
        average = averages.get(row.symbol)
        if average is not None and average.days < MIN_HISTORY_DAYS:
            average = None
        close = closes.get(row.symbol)
        figures[row.symbol] = DailyFigures(
            symbol=row.symbol,
            name=row.name,
            market_cap=row.market_cap,
            average_volume=float(average.volume) if average is not None else None,
            average_traded_value=float(average.traded_value) if average is not None else None,
            moving_average=(
                float(close.close) if close is not None and close.days == average_days else None
            ),
            high_52w=row.high_52w,
            low_52w=row.low_52w,
            in_fno=row.symbol in fno,
            delivery_pct=delivered.get(row.symbol),
            pe=ratios.get(row.symbol),
            trend_close=then.get(row.symbol),
        )
    return DayBasis(figures, rows)
