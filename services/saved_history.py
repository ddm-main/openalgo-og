"""Past candles from the database, asking the broker only for the days not saved yet.

A finished day's candles do not change, except that a split or a bonus puts them
on another scale. So the last saved day is asked for again once a day, together
with the newer days, and everything is downloaded afresh when it differs. Today's
candles are never saved, because they are still changing.
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from database import price_history_db as store
from database.price_history_db import Saved, Series
from utils.logging import get_logger
from utils.trading_calendar import is_trading_day

logger = get_logger(__name__)

Result = tuple[bool, dict[str, Any], int]
Rows = list[dict[str, Any]]

_IST = ZoneInfo("Asia/Kolkata")
_FIELDS = ("timestamp", "open", "high", "low", "close", "volume", "oi")
#: Minutes, hours and days. A week's or a month's candle covers days that are not over.
_SAVED_INTERVALS = re.compile(r"\d+(m|h)|1?[Dd]")
#: Exchanges whose holidays are the stock market's. Others may trade on some of those days.
_STOCK_CALENDAR = frozenset({"NSE", "BSE", "NFO", "BFO", "NSE_INDEX", "BSE_INDEX"})
#: Brokers have rescaled a price for a split or a bonus by the open.
_CHECK_FROM = time(9, 0)
#: A close this far from the saved one, as a share of it, is on another scale.
_SAME_PRICE = 1e-4
#: Older candles this many days away from the saved ones are not joined to them.
_LONGEST_HOLE = 30
_ONE_DAY = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class _Table:
    """Candles as one array for each field, each in the type the broker sent."""

    columns: dict[str, np.ndarray]

    def __len__(self) -> int:
        return len(self.columns["timestamp"])

    def take(self, wanted: np.ndarray) -> _Table:
        return _Table({name: values[wanted] for name, values in self.columns.items()})

    @property
    def day(self) -> np.ndarray:
        """Each candle's date in IST, as days since 1970."""
        return (self.columns["timestamp"].astype(np.int64) + 19_800) // 86_400

    def between(self, first: date, last: date) -> _Table:
        day = self.day
        return self.take((day >= _number(first)) & (day <= _number(last)))

    def rows(self) -> Rows:
        lists = [self.columns[name].tolist() for name in _FIELDS]
        return [dict(zip(_FIELDS, values, strict=True)) for values in zip(*lists, strict=True)]


def _number(day: date) -> int:
    return (day - date(1970, 1, 1)).days


def _now() -> datetime:
    """The time in IST, as the database stores it: without a zone."""
    return datetime.now(_IST).replace(tzinfo=None)


def _as_day(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _table(rows: Any) -> _Table | None:
    """The broker's rows, or None when they are not plain candles that can be saved."""
    if not isinstance(rows, list) or not rows:
        return None
    if any(not isinstance(row, dict) or set(row) != set(_FIELDS) for row in rows):
        return None
    columns = {name: np.array([row[name] for row in rows]) for name in _FIELDS}
    for values in columns.values():
        if values.dtype.kind not in "iuf" or not np.isfinite(values).all():
            return None
    return _Table(columns)


def _join(older: _Table, newer: _Table) -> _Table:
    """Both, in order, each time once; the newer one's where they share a time."""
    times = np.concatenate([newer.columns["timestamp"], older.columns["timestamp"]])
    _each, first = np.unique(times, return_index=True)
    return _Table(
        {
            name: np.concatenate([newer.columns[name], older.columns[name]])[first]
            for name in _FIELDS
        }
    )


def _pack(table: _Table) -> bytes:
    buffer = io.BytesIO()
    np.savez_compressed(buffer, **table.columns)  # type: ignore[arg-type]  # numpy's stub reads the names as its own flag
    return buffer.getvalue()


def _unpack(packed: bytes) -> _Table:
    with np.load(io.BytesIO(packed), allow_pickle=False) as arrays:
        return _Table({name: arrays[name] for name in _FIELDS})


def _on_another_scale(saved: _Table, fresh: _Table) -> bool:
    """Whether the broker now gives different closes for candles that are saved."""
    _times, mine, theirs = np.intersect1d(
        saved.columns["timestamp"], fresh.columns["timestamp"], return_indices=True
    )
    before = saved.columns["close"][mine].astype(float)
    now = fresh.columns["close"][theirs].astype(float)
    return bool((np.abs(now - before) > np.abs(before) * _SAME_PRICE).any())


def _traded(exchange: str, first: date, last: date) -> bool:
    """Whether the exchange may have traded on any day between two dates."""
    day = first
    while day <= last:
        if is_trading_day(day) or (exchange not in _STOCK_CALENDAR and day.weekday() < 5):  # noqa: PLR2004 - Saturday
            return True
        day += _ONE_DAY
    return False


def _is_checked(saved: Saved, now: datetime) -> bool:
    """Whether the saved candles were compared with the broker's since the last morning."""
    morning = datetime.combine(now.date(), _CHECK_FROM)
    return saved.checked_at >= (morning if now >= morning else morning - _ONE_DAY)


def _keep(
    series: Series, days: tuple[date, date], table: _Table, now: datetime, checked: datetime
) -> None:
    """Save the finished days. A save that fails costs only a later download."""
    past = table.between(days[0], min(days[1], now.date() - _ONE_DAY))
    if not len(past):
        return
    # Only up to the last day that has a candle: one the broker had not sent yet is asked for again.
    last = date(1970, 1, 1) + timedelta(days=int(past.day.max()))
    try:
        store.save(series, Saved(days[0], last, _pack(past), checked))
    except IntegrityError:
        logger.debug("Another request saved %s first", series)
    except SQLAlchemyError:
        logger.exception("Past candles of %s:%s were not saved", series.exchange, series.symbol)


def _saved(series: Series) -> Saved | None:
    try:
        return store.read(series)
    except SQLAlchemyError:
        logger.exception("Saved candles of %s:%s could not be read", series.exchange, series.symbol)
        return None


def _all_afresh(
    series: Series, first: date, last: date, ask: Callable[[date, date], Result], now: datetime
) -> Result:
    result = ask(first, last)
    table = _table(result[1].get("data")) if result[0] else None
    if table is not None:
        _keep(series, (first, last), table, now, now)
    return result


def _start_of_asking(series: Series, saved: Saved, last: date, now: datetime) -> date | None:
    """The first of the newer days to ask for, or None when nothing newer is needed."""
    if not _is_checked(saved, now):
        return saved.last_day
    yesterday = now.date() - _ONE_DAY
    if _traded(series.exchange, saved.last_day + _ONE_DAY, min(last, yesterday)):
        return saved.last_day + _ONE_DAY
    return now.date() if last >= now.date() else None


class _CannotJoinError(Exception):
    """The broker's answer cannot be added to the saved candles; ``result`` is what to return."""

    def __init__(self, result: Result) -> None:
        super().__init__("The broker's candles cannot be joined to the saved ones")
        self.result = result


def _more(
    ask: Callable[[date, date], Result], days: tuple[date, date], whole: tuple[date, date]
) -> _Table | None:
    """The broker's candles between two dates, or None when it has none.

    Raises:
        _CannotJoinError: With the refusal, or with the whole range as the
            broker sends it when its rows are not plain candles.
    """
    result = ask(*days)
    if not result[0]:
        raise _CannotJoinError(result)
    rows = result[1].get("data")
    table = _table(rows)
    if table is None and rows:
        raise _CannotJoinError(ask(*whole))
    return table


def _extended(
    series: Series,
    saved: Saved,
    whole: tuple[date, date],
    ask: Callable[[date, date], Result],
    now: datetime,
) -> _Table | None:
    """The saved candles with what they lack of a range, or None when they are out of date."""
    first, last = whole
    table = _unpack(saved.packed)
    checked, grew = saved.checked_at, False
    newer_from = _start_of_asking(series, saved, last, now)
    if newer_from is not None:
        fresh = _more(ask, (newer_from, max(last, newer_from)), whole)
        if fresh is not None:
            if _on_another_scale(table, fresh):
                return None
            table = _join(table, fresh)
            if newer_from < now.date():
                checked, grew = now, True
    if first < saved.first_day:
        older = _more(ask, (first, saved.first_day - _ONE_DAY), whole)
        table, grew = table if older is None else _join(table, older), True
    if grew:
        days = (min(first, saved.first_day), max(last, saved.last_day))
        _keep(series, days, table, now, checked)
    return table


def load(
    series: Series, start: Any, end: Any, ask: Callable[[date, date], Result]
) -> Result | None:
    """Candles between two dates, from the database as far as they are saved.

    Args:
        series: Which candles.
        start: The first date, as a date or as YYYY-MM-DD.
        end: The last date, the same way.
        ask: Downloads the candles between two dates from the broker.

    Returns:
        The same result the broker's download gives, or None when candles of
        this kind are not saved and the caller must ask the broker itself.
    """
    first, last = _as_day(start), _as_day(end)
    now = _now()
    if first is None or last is None or not first <= last or first >= now.date():
        return None
    if not _SAVED_INTERVALS.fullmatch(series.interval):
        return None
    saved = _saved(series)
    hole = timedelta(days=_LONGEST_HOLE)
    if saved is None or first > saved.last_day + hole:
        return _all_afresh(series, first, last, ask, now)
    if last < saved.first_day - hole:
        return ask(first, last)
    try:
        table = _extended(series, saved, (first, last), ask, now)
    except _CannotJoinError as refused:
        return refused.result
    if table is None:
        return _all_afresh(series, first, last, ask, now)
    return True, {"status": "success", "data": table.between(first, last).rows()}, 200
