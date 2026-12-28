"""Past candles for a test: from what an earlier test saved, else from the broker."""

from __future__ import annotations

import io
from datetime import date, timedelta
from typing import Any

import numpy as np

from database import stock_filter_db, trade_setups_db
from services.stock_filter.clock import now_ist, stored
from services.trade_setups.rules import MARKET_OPEN, Candles
from utils.logging import get_logger

logger = get_logger(__name__)

_FIELDS = ("time", "open", "high", "low", "close", "volume")
_PRICES = ("open", "high", "low", "close")
#: A price this near a whole paisa is one.
_EXACT = 1e-6
_MOST_PAISE = 2**31
_MARKET_CLOSE = 15 * 60 + 30
#: Options trade until 15:45 since 7 December 2026, and until 15:30 on their expiry day. NSE's daily
#: file counts those minutes, so candles without them would never agree with it.
_OPTIONS_CLOSE = 15 * 60 + 45
_OPTION_EXCHANGES = frozenset({"NFO", "BFO"})
#: The minutes of a daily candle.
WHOLE_DAY = 375


class CandlesUnavailable(Exception):
    """The broker is not logged in, so no stock's candles can be had; the message is for the trader."""


def _pack(candles: Candles) -> bytes:
    """Candles as bytes. Prices in whole paise are kept as steps between them, in under half the room."""
    table = {name: getattr(candles, name) for name in _FIELDS}
    paise = {name: np.round(table[name] * 100) for name in _PRICES}
    if len(candles) and all(
        (np.abs(paise[name] / 100 - table[name]) < _EXACT).all() and paise[name].max() < _MOST_PAISE
        for name in _PRICES
    ):
        whole = {name: paise[name].astype(np.int64) for name in _PRICES}
        close = whole["close"]
        steps = {name: whole[name] - close for name in ("open", "high", "low")}
        steps |= {"close": np.diff(close, prepend=0), "time": np.diff(table["time"], prepend=0)}
        table |= {f"{name}_steps": values.astype(np.int32) for name, values in steps.items()}
        for name in steps:
            del table[name]
        if (table["volume"] == np.round(table["volume"])).all() and (
            table["volume"].max() < _MOST_PAISE
        ):
            table["volume"] = table["volume"].astype(np.int32)
    buffer = io.BytesIO()
    np.savez_compressed(buffer, **table)
    return buffer.getvalue()


def _unpack(packed: bytes, minutes: int) -> Candles:
    with np.load(io.BytesIO(packed), allow_pickle=False) as arrays:
        table = {name: arrays[name] for name in arrays.files}
    if "close_steps" in table:
        close = np.cumsum(table.pop("close_steps"), dtype=np.int64)
        table["time"] = np.cumsum(table.pop("time_steps"), dtype=np.int64)
        for name in ("open", "high", "low"):
            table[name] = (table.pop(f"{name}_steps") + close) / 100
        table["close"] = close / 100
    for name in _PRICES:
        # Saved before steps were used: whole paise.
        if table[name].dtype == np.int32:
            table[name] = table[name] / 100
    table["volume"] = table["volume"].astype(np.float64)
    return Candles(minutes=minutes, **table)


def _take(candles: Candles, wanted: Any) -> Candles:
    return Candles(
        minutes=candles.minutes, **{name: getattr(candles, name)[wanted] for name in _FIELDS}
    )


def clean(rows: list[dict[str, Any]], minutes: int, close: int = _MARKET_CLOSE) -> Candles:
    """The broker's rows as candles: market hours only, in order, each time once, prices whole."""
    table = np.array(
        [
            [row["timestamp"], row["open"], row["high"], row["low"], row["close"], row["volume"]]
            for row in rows
        ],
        dtype=np.float64,
    ).reshape(-1, 6)
    table = table[np.isfinite(table).all(axis=1) & (table[:, 1:5] > 0).all(axis=1)]
    if minutes == WHOLE_DAY:
        # Brokers stamp a daily candle at midnight, in IST or UTC; both fall on its day in IST.
        day = (table[:, 0] + 19_800) // 86_400
        table[:, 0] = day * 86_400 - 19_800 + MARKET_OPEN * 60
    _times, first = np.unique(table[:, 0], return_index=True)
    table = table[first]
    candles = Candles(
        time=table[:, 0].astype(np.int64),
        open=table[:, 1],
        high=table[:, 2],
        low=table[:, 3],
        close=table[:, 4],
        volume=table[:, 5],
        minutes=minutes,
    )
    minute = candles.minute
    return _take(candles, (minute >= MARKET_OPEN) & (minute < close))


def join(before: Candles, after: Candles) -> Candles:
    both = Candles(
        minutes=before.minutes,
        **{name: np.concatenate([getattr(before, name), getattr(after, name)]) for name in _FIELDS},
    )
    _times, first = np.unique(both.time, return_index=True)
    return _take(both, first)


def _download(stock: tuple[str, str, int], first: date, last: date, api_key: str) -> Candles | None:
    """Ask the broker for candles, or None when it has none to give for this stock."""
    from services.history_service import get_history

    exchange, symbol, minutes = stock
    ok, response, code = get_history(
        symbol,
        exchange,
        "D" if minutes == WHOLE_DAY else f"{minutes}m",
        first.isoformat(),
        last.isoformat(),
        api_key=api_key,
        background=True,
        # They are saved here, cleaned and with splits and bonuses looked up.
        save=False,
    )
    if not ok:
        logger.warning("No candles for %s:%s: %s", exchange, symbol, response.get("message"))
        if code == 403:
            raise CandlesUnavailable("Your broker is not logged in. Log in, then try again.")
        return None
    close = _OPTIONS_CLOSE if exchange in _OPTION_EXCHANGES else _MARKET_CLOSE
    return clean(response.get("data") or [], minutes, close)


def _is_cut_short(exchange: str, saved: Candles) -> bool:
    """Whether an option's candles were saved before the minutes after 15:30 were kept."""
    return exchange in _OPTION_EXCHANGES and not (saved.minute >= _MARKET_CLOSE).any()


def between(candles: Candles, first: date, last: date) -> Candles:
    """The candles of the days from one date to another."""
    epoch = date(1970, 1, 1)
    day = candles.day
    return _take(candles, (day >= (first - epoch).days) & (day <= (last - epoch).days))


def first_of(candles: Candles, count: int) -> Candles:
    """The first ``count`` candles."""
    return _take(candles, slice(0, count))


def _missing(have: tuple[date, date], first: date, last: date) -> list[tuple[date, date]]:
    """The dates to ask for so that nothing between the saved and the wanted is left out."""
    one = timedelta(days=1)
    gaps = []
    if first < have[0]:
        gaps.append((first, have[0] - one))
    if last > have[1]:
        gaps.append((have[1] + one, last))
    return gaps


def load(stock: tuple[str, str, int], first: date, last: date, api_key: str) -> Candles | None:
    """A stock's candles between two dates.

    Args:
        stock: Its exchange, symbol and candle minutes.
        first: The first date.
        last: The last date, which must be over: today's candles are still changing.
        api_key: The trader's OpenAlgo key.

    Returns:
        The candles, or None when the broker sent none.

    Raises:
        CandlesUnavailable: When the broker is not logged in.
    """
    exchange, symbol, minutes = stock
    saved = trade_setups_db.get_candles(*stock)
    if saved is not None and symbol in stock_filter_db.price_changes_between(
        saved[1], max(last, saved[1])
    ):
        # A split or bonus since then puts the saved prices on another scale.
        saved = None
    if saved is None:
        found = _download(stock, first, last, api_key)
        days = (first, last)
    else:
        found = _unpack(saved[2], minutes)
        if _is_cut_short(exchange, found):
            # One that has expired can no longer be had, and then what was saved is all there is.
            whole = _download(stock, saved[0], saved[1], api_key)
            if whole is not None and len(whole) > len(found):
                found = whole
                trade_setups_db.save_candles(
                    stock, (saved[0], saved[1]), _pack(found), stored(now_ist())
                )
        gaps = _missing((saved[0], saved[1]), first, last)
        for gap in gaps:
            more = _download(stock, *gap, api_key)
            if more is None:
                return None
            found = join(found, more)
        if not gaps:
            return between(found, first, last)
        days = (min(first, saved[0]), max(last, saved[1]))
    if found is None or not len(found):
        return None
    trade_setups_db.save_candles((exchange, symbol, minutes), days, _pack(found), stored(now_ist()))
    return between(found, first, last)


def saved_day(symbol: str, day: date, exchange: str = "NSE") -> Candles | None:
    """A stock's 1-minute candles of one day as a test saved them, or None when it saved none."""
    saved = trade_setups_db.get_candles(exchange, symbol, 1)
    if saved is None or not saved[0] <= day <= saved[1]:
        return None
    return between(_unpack(saved[2], 1), day, day)


def saved_days(symbol: str, first: date, last: date) -> Candles | None:
    """A stock's daily candles as a test saved them, or None when it saved none to that date."""
    saved = trade_setups_db.get_candles("NSE", symbol, WHOLE_DAY)
    if saved is None or not saved[0] <= last <= saved[1]:
        return None
    return between(_unpack(saved[2], WHOLE_DAY), first, last)


def with_today(
    stock: tuple[str, str, int], past: Candles, today: date, closed_by: int, api_key: str
) -> Candles | None:
    """Past candles with today's that have closed by a moment; None when today's cannot be had."""
    fresh = _download(stock, today, today, api_key)
    if fresh is None:
        return None
    joined = join(past, fresh)
    return _take(joined, joined.time + joined.minutes * 60 <= closed_by)
