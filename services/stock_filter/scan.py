"""Builds the day's stock list from live prices, and tries filters on NSE's last day."""

from __future__ import annotations

import threading
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from database import stock_filter_db as store
from database import trade_desk_db
from services.stock_filter import delivery, nse_daily
from services.stock_filter.clock import IST, now_ist, stored
from services.stock_filter.filters import (
    AVERAGE_DAYS,
    MIN_HISTORY_DAYS,
    SHARED,
    DailyFigures,
    FilterConfig,
    FilterConfigError,
    Kind,
    Quote,
    Side,
    day_change_pct,
    days_back,
    default_config,
    parse_config,
    passes_daily,
    side_before_volume,
    volume_passes,
)
from utils.logging import get_logger
from utils.trading_calendar import is_trading_day, prev_trading_day

logger = get_logger(__name__)

_MARKET_OPENS_MINUTE = 9 * 60 + 15
#: The first minute a live scan may run, once prices have settled a little.
FIRST_SCAN_MINUTE = _MARKET_OPENS_MINUTE + 5
_MARKET_CLOSES_MINUTE = 15 * 60 + 30

#: More stocks than this without a price means the list would mislead.
_MOST_UNPRICED = 0.10

#: Kept on the day's list while the clock has a scan to do and no broker to ask.
WAITING = "Waiting for your broker login. The scan starts by itself within a minute of it."

FAULT = "The scan stopped because of a fault in OpenAlgo. The details are in its error log."

#: Calendar days that hold 30 trading days.
_HISTORY_CALENDAR_DAYS = 50


class ScanError(Exception):
    """The scan could not be done; the message is written for the trader."""


# --- One job at a time -----------------------------------------------------

_job_lock = threading.Lock()
_job: str | None = None


@contextmanager
def claim(job: str) -> Iterator[bool]:
    """Hold the only job slot for the block. Yields False when another job has it.

    A load and a scan never overlap, so a scan does not read a half-loaded set
    of days and the broker is not asked for the same prices twice at once.
    """
    global _job
    with _job_lock:
        won = _job is None
        if won:
            _job = job
    try:
        yield won
    finally:
        if won:
            with _job_lock:
                _job = None


def running_job() -> str | None:
    """``load``, ``scan``, ``recheck``, ``swing`` or ``check`` while one runs."""
    return _job


# --- Settings --------------------------------------------------------------


def settings_for(user_id: str, kind: Kind = "stock") -> tuple[FilterConfig, bool]:
    """The filters of one list, and whether the lists are made every trading day.

    The starting set when never saved. One switch turns both lists on, and it is
    stored with each, so either of them being on counts.
    """
    enabled = store.makes_daily_lists(user_id)
    found = store.get_settings(user_id, kind)
    if found is None:
        return default_config(kind), enabled
    stored_config = found[0]
    start = default_config(kind).to_dict()
    # A filter added in an update is absent from settings saved before it, and
    # takes its starting value.
    filters = {**start["filters"], **stored_config["filters"]}
    if kind == "swing" and (day := store.get_settings(user_id)) is not None:
        # Saved by a version that kept a set for each list: the intraday one counts for both.
        filters.update({key: day[0]["filters"][key] for key in SHARED if key in day[0]["filters"]})
    return parse_config({**start, **stored_config, "filters": filters}, kind), enabled


# --- Inputs from the broker ------------------------------------------------


def listed_symbols(exchange: str, column: str) -> frozenset[str]:
    from database.symbol import SymToken, db_session

    field = getattr(SymToken, column)
    rows = db_session.query(field).filter(SymToken.exchange == exchange).distinct()
    return frozenset(value for (value,) in rows if value)


def broker_stocks() -> frozenset[str]:
    """The NSE stocks the broker lists, which are the only ones that can be traded.

    Raises:
        ScanError: When the broker's list is not downloaded.
    """
    listed = listed_symbols("NSE", "symbol")
    if not listed:
        raise ScanError("Your broker's stock list is not downloaded. Open Master Contract.")
    return listed


def api_key_for(user_id: str) -> str:
    from database.auth_db import get_api_key_for_tradingview

    key = get_api_key_for_tradingview(user_id)
    if not key:
        raise ScanError("OpenAlgo has no API key yet. Create one on the API Key page.")
    return key


def broker_logged_in(user_id: str) -> bool:
    """Whether a broker session is there to ask for prices. An expired one can still read as there."""
    from services.strategy_module.order_dispatch import resolve_session

    try:
        api_key = api_key_for(user_id)
    except ScanError:
        # The scan itself says what is missing.
        return True
    token, _broker, _account, error = resolve_session(api_key)
    return error is None and token is not None


def _positive(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if 0 < value < float("inf") else None


def _quote(data: Any) -> Quote | None:
    """A broker quote with a price, a previous close and a volume, or None."""
    if not isinstance(data, Mapping):
        return None
    price = _positive(data.get("ltp"))
    previous_close = _positive(data.get("prev_close"))
    volume = data.get("volume")
    if price is None or previous_close is None or volume is None:
        return None
    traded = 0.0 if volume == 0 else _positive(volume)
    if traded is None:
        return None
    return Quote(price, previous_close, _positive(data.get("open")), traded)


def live_quotes(symbols: list[str], api_key: str) -> dict[str, Quote]:
    from services.quotes_service import get_multiquotes, quote_rows

    ok, response, code = get_multiquotes(
        [{"symbol": symbol, "exchange": "NSE"} for symbol in symbols], api_key=api_key
    )
    if not ok:
        logger.warning("Stock scan got no quotes (%s): %s", code, response.get("message"))
        raise ScanError(
            "Your broker is not logged in. Log in, then scan again."
            if code == 403
            else "Your broker did not send live prices. Scan again in a few minutes."
        )
    quotes: dict[str, Quote] = {}
    for (symbol, _exchange), row in quote_rows(response).items():
        quote = _quote(row)
        if quote is not None:
            quotes[symbol] = quote
    return quotes


def average_volume_by(candles: list[Any], cutoff_minute: int, today: date) -> float | None:
    """Average volume traded from the open to ``cutoff_minute``, over the last 30 past days.

    Args:
        candles: Broker candles with an epoch-second ``timestamp`` and a ``volume``.
        cutoff_minute: Minutes since midnight IST; a candle that starts at or
            after it is left out.
        today: Left out, along with anything later.

    Returns:
        The average, or None with too few days to take one over.
    """
    totals: dict[date, float] = {}
    for candle in candles:
        moment = datetime.fromtimestamp(candle["timestamp"], IST)
        minute = moment.hour * 60 + moment.minute
        if moment.date() >= today or minute < _MARKET_OPENS_MINUTE:
            continue
        totals.setdefault(moment.date(), 0.0)
        if minute < cutoff_minute:
            totals[moment.date()] += float(candle["volume"])
    recent = sorted(totals, reverse=True)[:AVERAGE_DAYS]
    if len(recent) < MIN_HISTORY_DAYS:
        return None
    return sum(totals[day] for day in recent) / len(recent)


def _usual_volume_by_now(symbol: str, now: datetime, api_key: str) -> float | None:
    from services.history_service import get_history

    # Whole candles only, so the average never covers more time than today does.
    minute = (now.hour * 60 + now.minute) // 5 * 5
    interval = "15m" if minute % 15 == 0 else "5m"
    today = now.date()
    ok, response, _code = get_history(
        symbol,
        "NSE",
        interval,
        (today - timedelta(days=_HISTORY_CALENDAR_DAYS)).isoformat(),
        prev_trading_day(today).isoformat(),
        api_key=api_key,
        background=True,
    )
    if not ok:
        logger.warning("No past volume for %s: %s", symbol, response.get("message"))
        return None
    return average_volume_by(response.get("data") or [], minute, today)


# --- Judging ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class VolumeMatch:
    rule: str
    compared: float | None


def match_volume(
    daily: DailyFigures, quote: Quote, config: FilterConfig, usual_by_now: Any
) -> VolumeMatch | None:
    """How a stock passes the volume filter: a full day's average, else the usual by this time."""
    if not config.on("volume"):
        return VolumeMatch("off", None)
    if volume_passes(quote.volume, daily.average_volume, config):
        return VolumeMatch("full_day", daily.average_volume)
    if usual_by_now is not None:
        usual = usual_by_now(daily.symbol)
        if volume_passes(quote.volume, usual, config):
            return VolumeMatch("by_time", usual)
    return None


def item_of(daily: DailyFigures, quote: Quote, side: Side, match: VolumeMatch) -> dict[str, Any]:
    """A stock on a list, with the values it was listed on."""
    return {
        "symbol": daily.symbol,
        "name": daily.name,
        "side": side,
        "price": quote.price,
        "change_pct": round(day_change_pct(quote), 2),
        "volume": int(quote.volume),
        "compared_volume": match.compared,
        "volume_rule": match.rule,
        "market_cap": daily.market_cap,
    }


def back_of(config: FilterConfig, delivered: date | None = None) -> nse_daily.Back:
    """How far back these filters look. ``delivered`` is the day whose delivery figures count."""
    trend = int(config.number("trend", "days")) if config.on("trend") else 0
    return nse_daily.Back(int(config.number("moving_average", "days")), trend, delivered)


def still_passes(
    daily: DailyFigures,
    quote: Quote,
    config: FilterConfig,
    side: str,
    usual_by_now: Callable[[str], float | None],
) -> bool:
    """Whether a listed stock still passes on the side it is listed for.

    One listed for trading more than usual by its time is held to the same
    rule. When its usual volume cannot be had, it is given the benefit of the doubt.
    """
    if side_before_volume(daily, quote, config) != side:
        return False
    if match_volume(daily, quote, config, None) is not None:
        return True
    usual = usual_by_now(daily.symbol)
    return usual is None or volume_passes(quote.volume, usual, config)


@dataclass(frozen=True, slots=True)
class _Found:
    """What a scan found."""

    items: list[dict[str, Any]]
    #: Listed stocks that were checked and no longer pass. One without a price is not among them.
    failed: set[str]
    #: How many were checked, and how many could not be.
    counts: tuple[int, int]


def _build(
    config: FilterConfig,
    now: datetime,
    api_key: str,
    listed_now: Mapping[str, str] | None,
    skip: Collection[str] = (),
) -> _Found:
    """The stocks that qualify now, and the listed ones that no longer do.

    Args:
        config: The filters.
        now: When.
        api_key: The trader's key.
        listed_now: The stocks on the list with their sides, or None to make the list.
        skip: Stocks taken off the list today, which are not looked at again.
    """
    newest = prev_trading_day(now.date())
    sessions = nse_daily.sessions_back_from(newest, days_back(config), store.loaded_dates())
    need_extras(config, sessions[:1])
    fno = listed_symbols("NFO", "name") if config.on("fno_only") else frozenset()
    basis = nse_daily.basis(sessions[0], sessions, back_of(config), fno, now.date())
    here = listed_now or {}
    wanted = [
        daily
        for daily in basis.figures.values()
        if daily.symbol not in skip and passes_daily(daily, config)
    ]
    # The filters can be changed during the day.
    failed = {
        symbol
        for symbol in here
        if symbol in basis.figures and not passes_daily(basis.figures[symbol], config)
    }
    if not wanted:
        return _Found([], failed, (0, 0))
    listed = broker_stocks()
    quotes = live_quotes([daily.symbol for daily in wanted if daily.symbol in listed], api_key)
    unpriced = len(wanted) - len(quotes)
    if unpriced > len(wanted) * _MOST_UNPRICED:
        raise ScanError(
            f"Your broker sent no price for {unpriced} of {len(wanted)} stocks, so no list was "
            "made. Scan again in a few minutes."
        )

    def usual(symbol: str) -> float | None:
        return _usual_volume_by_now(symbol, now, api_key)

    items = []
    for daily in wanted:
        quote = quotes.get(daily.symbol)
        if quote is None:
            continue
        if daily.symbol in here:
            if not still_passes(daily, quote, config, here[daily.symbol], usual):
                failed.add(daily.symbol)
            continue
        side = side_before_volume(daily, quote, config)
        if side is None:
            continue
        match = match_volume(daily, quote, config, usual if listed_now is None else None)
        if match is not None:
            items.append(item_of(daily, quote, side, match))
    return _Found(items, failed, (len(wanted) - unpriced, unpriced))


def traded_on(user_id: str, day: date) -> set[str]:
    """The stocks with a trade on a day, open or closed, or with one being opened now."""
    midnight = datetime.combine(day, datetime.min.time())
    rows = trade_desk_db.trades_between(user_id, midnight, midnight + timedelta(days=1))
    return {row["signal_symbol"] for row in (*rows, *trade_desk_db.active_trades(user_id))}


def _refuse_outside_market(now: datetime) -> None:
    if not is_trading_day(now.date()):
        raise ScanError("The market is closed today. Use Try on the last trading day instead.")
    minute = now.hour * 60 + now.minute
    if not FIRST_SCAN_MINUTE <= minute < _MARKET_CLOSES_MINUTE:
        raise ScanError("Live scans run from 9:20 AM to 3:30 PM on trading days.")


def run_scan(user_id: str, *, first: bool) -> None:
    """Make the day's list (``first``), or update it later in the day.

    An update adds the stocks that qualify by then and takes off those that no
    longer do. A stock taken off is not looked at again that day, and one with a
    trade today stays on.

    The outcome, good or bad, is stored on the day's list for the page to show.
    """
    now = now_ist()
    today = now.date()
    try:
        _refuse_outside_market(now)
        config, _enabled = settings_for(user_id)
        listed = None if first else store.get_list(user_id, today)
        rows = [] if listed is None else listed["stocks"]
        found = _build(
            config,
            now,
            api_key_for(user_id),
            None if first else {row["symbol"]: row["side"] for row in rows if not row["removed"]},
            {row["symbol"] for row in rows if row["removed"]},
        )
        traded = traded_on(user_id, today)
    except (ScanError, FilterConfigError, nse_daily.NseDataError) as error:
        store.record_failure(user_id, today, str(error), stored(now_ist()))
        return
    except Exception:
        logger.exception("Stock scan failed")
        store.record_failure(user_id, today, FAULT, stored(now_ist()))
        return
    at = stored(now_ist())
    if first:
        store.save_list(user_id, today, found.items, found.counts, at, keep=traded)
        logger.info("Stock scan: %d stock(s)", len(found.items))
        return
    added, dropped = store.update_list(
        user_id, today, found.items, found.failed, traded, found.counts, at
    )
    logger.info("Stock list updated: %d added, %d taken off", added, dropped)


def need_extras(config: FilterConfig, days: Iterable[date]) -> None:
    """Refuse a filter whose figures are not here, rather than list nothing without a reason."""
    if config.on("delivery") and delivery.missing(days):
        raise ScanError("NSE's delivery figures are not loaded yet. Press Load NSE data.")
    if config.on("pe") and not store.fundamentals():
        raise ScanError(
            "The P/E filter needs a company figures file. Upload one below, or turn it off."
        )


# --- On past data ----------------------------------------------------------


def newest_loaded(loaded: Mapping[date, int], now: datetime) -> date:
    """The newest day with figures, or the one that should have some."""
    return max((day for day, shares in loaded.items() if shares > 0), default=None) or (
        nse_daily.newest_expected(now)
    )


def judge_closed_day(
    config: FilterConfig, sessions: list[date], judged: date, delivered: date
) -> list[tuple[DailyFigures, Quote]]:
    """Every share's figures and closing price on the newest of these days.

    Averages stop the day before, as they would have on that day.
    """
    fno = listed_symbols("NFO", "name") if config.on("fno_only") else frozenset()
    back = back_of(config, delivered)
    basis = nse_daily.basis(sessions[0], sessions[1:], back, fno, judged)
    return [
        (basis.figures[row.symbol], Quote(row.close, row.previous_close, row.open, row.volume))
        for row in basis.rows
    ]


def try_on_last_day(config: FilterConfig, now: datetime) -> dict[str, Any]:
    """What the filters would have listed on NSE's newest loaded day, at its close.

    Raises:
        NseDataError: When NSE's figures are not loaded.
        ScanError: When a filter's own figures are not here.
    """
    loaded = store.loaded_dates()
    newest = newest_loaded(loaded, now)
    sessions = nse_daily.sessions_back_from(newest, days_back(config) + 1, loaded)
    need_extras(config, sessions[1:2])
    judged = judge_closed_day(config, sessions, newest, sessions[1])
    items = []
    for daily, quote in judged:
        side = side_before_volume(daily, quote, config)
        match = match_volume(daily, quote, config, None) if side is not None else None
        if side is not None and match is not None:
            items.append(item_of(daily, quote, side, match))
    items.sort(key=lambda item: -abs(item["change_pct"]))
    return {"trade_date": newest.isoformat(), "checked": len(judged), "stocks": items}
