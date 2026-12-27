"""A past test: picks each day's stocks, loads their candles, walks the days, stores the result.

A day's list is made from what was known at the time: NSE's figures of the days
before it, and that day's own candles up to the minute of each scan. The day's
high and low are used only to leave out stocks that could not have passed at
any minute, which saves downloads and changes no list.
"""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np

from database import stock_filter_db, trade_setups_db
from services.stock_filter import delivery, nse_daily, scan
from services.stock_filter.clock import now_ist, stored
from services.stock_filter.filters import (
    AVERAGE_DAYS,
    MIN_HISTORY_DAYS,
    DailyFigures,
    FilterConfig,
    FilterConfigError,
    Quote,
    Side,
    day_change_pct,
    passes_daily,
    side_before_volume,
)
from services.trade_setups import past_candles, results, simulate
from services.trade_setups.rules import MARKET_OPEN, Candles
from services.trade_setups.settings import (
    CANDLE_MINUTES,
    MOST_SYMBOLS,
    SetupError,
    minutes_of,
    split_symbols,
)
from utils.db_sessions import remove_all_scoped_sessions
from utils.logging import get_logger
from utils.trading_calendar import is_trading_day, prev_trading_day

logger = get_logger(__name__)

MOST_DAYS = 60
#: A swing test reads one candle a day, so it can go back further.
MOST_SWING_DAYS = 500
MOST_SETUPS = 4
#: More stocks than this would take over an hour to download from most brokers.
MOST_DOWNLOADS = 900

#: Calendar days of candles before the first day tested, for averages to settle.
WARM_UP_DAYS = 50
SWING_WARM_UP_DAYS = 300

#: More missing stocks than this and the result would mislead.
_MOST_MISSING = 0.10

NIFTY = ("NSE_INDEX", "NIFTY")
_EPOCH = date(1970, 1, 1)


class TestRefused(Exception):
    """The test cannot be done; the message is written for the trader."""


class _Stopped(Exception):
    """The trader stopped the test."""


@dataclass(frozen=True, slots=True)
class TestRequest:
    """What to test: named setups, the days, and which stocks."""

    setups: Mapping[str, Mapping[str, Any]]
    days: int
    #: Stocks for every setup, or empty to use the ones each setup names.
    symbols: tuple[str, ...]
    worse_pct: float
    kind: str = "stock"

    def to_dict(self) -> dict[str, Any]:
        return {
            # A list, because the server sorts the names of a JSON object.
            "setups": [{"name": name, "config": dict(cfg)} for name, cfg in self.setups.items()],
            "days": self.days,
            "symbols": list(self.symbols),
            "worse_pct": self.worse_pct,
            "kind": self.kind,
        }


def parse_symbols(raw: Any) -> tuple[str, ...]:
    """The stocks a trader typed, each once, in order."""
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise SetupError("The list of stocks could not be read. Reload the page.")
    symbols = tuple(dict.fromkeys(item.strip().upper() for item in raw if item.strip()))
    if len(symbols) > MOST_SYMBOLS:
        raise SetupError(f"Choose at most {MOST_SYMBOLS} stocks.")
    return symbols


def parse_request(
    raw: Mapping[str, Any], setups: Mapping[str, Mapping[str, Any]], kind: str = "stock"
) -> TestRequest:
    """Check a test's own settings. ``setups`` have been checked already."""
    if not 1 <= len(setups) <= MOST_SETUPS:
        raise SetupError(f"Choose 1 to {MOST_SETUPS} setups to test.")
    days, worse = raw.get("days"), raw.get("worse_pct")
    most = MOST_SWING_DAYS if kind == "swing" else MOST_DAYS
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= most:
        raise SetupError(f"Test between 1 and {most} trading days.")
    if isinstance(worse, bool) or not isinstance(worse, (int, float)) or not 0 <= worse <= 5:
        raise SetupError("The allowance for a worse price must be between 0 and 5%.")
    return TestRequest(setups, days, parse_symbols(raw.get("symbols")), float(worse), kind)


# --- Which days and stocks ---------------------------------------------------


def _day_number(day: date) -> int:
    return (day - _EPOCH).days


def _trading_days(count: int, now: datetime) -> list[date]:
    """The last ``count`` trading days that are over, oldest first."""
    day = now.date()
    if not is_trading_day(day) or now.hour < 16:
        day = prev_trading_day(day)
    days = [day]
    while len(days) < count:
        days.append(prev_trading_day(days[-1]))
    return days[::-1]


@dataclass(frozen=True, slots=True)
class _Candidate:
    """A stock that could have passed the filters at some minute of a day."""

    daily: DailyFigures
    previous_close: float


def _could_pass(previous_close: float, high: float, low: float, config: FilterConfig) -> bool:
    """Whether any price between a day's low and high would meet the filters that name one."""
    if config.on("price") and (
        high < config.number("price", "min") or low > config.number("price", "max")
    ):
        return False
    up = (high / previous_close - 1) * 100
    down = (1 - low / previous_close) * 100
    least = config.number("day_change", "min_pct") if config.on("day_change") else 0.0
    # Rounded like the filter itself, so an exact 5% is judged the same way.
    return (config.direction != "sell" and round(up, 6) > least) or (
        config.direction != "buy" and round(down, 6) > least
    )


def candidates(
    config: FilterConfig, days: Sequence[date], loaded: dict[date, int]
) -> dict[date, dict[str, _Candidate]]:
    """For each day, the stocks worth downloading, with the figures known that morning."""
    fno = scan.listed_symbols("NFO", "name") if config.on("fno_only") else frozenset()
    found = {}
    for day in days:
        before = nse_daily.sessions_back_from(prev_trading_day(day), AVERAGE_DAYS, loaded)
        basis = nse_daily.basis(before[0], before, scan.average_days(config), fno, day)
        ranges = stock_filter_db.ranges_on(day)
        found[day] = {
            row.symbol: _Candidate(basis.figures[row.symbol], row.previous_close)
            for row in stock_filter_db.shares_on(day)
            if row.symbol in basis.figures
            and row.symbol in ranges
            and passes_daily(basis.figures[row.symbol], config)
            and _could_pass(row.previous_close, *ranges[row.symbol], config)
        }
    return found


def _usual_volume(candles: Candles, before: int, minute: int) -> float | None:
    """The average volume traded by a minute over the 30 days before a day."""
    day = candles.day
    past = np.unique(day[day < before])[-AVERAGE_DAYS:]
    if len(past) < MIN_HISTORY_DAYS:
        return None
    counted = (day >= past[0]) & (day < before) & (candles.minute < minute)
    return float(candles.volume[counted].sum() / len(past))


def _quote_at(candles: Candles, day: int, minute: int, previous_close: float) -> Quote | None:
    """What a scan at a minute would have seen: only candles that had closed by then."""
    first, last = np.searchsorted(candles.day, [day, day + 1])
    seen = int(np.searchsorted(candles.minute[first:last] + candles.minutes, minute, side="right"))
    if seen == 0:
        return None
    end = first + seen
    return Quote(
        float(candles.close[end - 1]),
        previous_close,
        float(candles.open[first]),
        float(candles.volume[first:end].sum()),
    )


def watch_list(
    config: FilterConfig,
    day: date,
    stocks: Mapping[str, _Candidate],
    candles: Mapping[str, Candles],
) -> list[simulate.Watched]:
    """The list the filters would have made that day, from the first scan to the last."""
    number = _day_number(day)
    first, last = minutes_of(config.scan_time), minutes_of(config.last_entry_time)
    joined: dict[str, tuple[int, float, Side]] = {}
    for minute in range(first, last + 1, config.recheck_minutes):
        for symbol, stock in stocks.items():
            if symbol in joined or symbol not in candles:
                continue
            quote = _quote_at(candles[symbol], number, minute, stock.previous_close)
            side = side_before_volume(stock.daily, quote, config) if quote is not None else None
            if quote is None or side is None:
                continue
            # The usual volume by this time is asked only at the first scan, as the live one does.
            usual = (
                (lambda name, at=minute: _usual_volume(candles[name], number, at))
                if minute == first
                else None
            )
            if scan.match_volume(stock.daily, quote, config, usual) is not None:
                joined[symbol] = (minute, -abs(day_change_pct(quote)), side)
    ordered = sorted(joined.items(), key=lambda item: item[1][:2])
    return [simulate.Watched(symbol, side, at) for symbol, (at, _move, side) in ordered]


# --- The job -----------------------------------------------------------------


class _Job:
    """One running test: its progress, and the steps in order."""

    def __init__(self, test_id: int, user_id: str, request: TestRequest) -> None:
        self.test_id = test_id
        self.user_id = user_id
        self.request = request
        self.api_key = scan.api_key_for(user_id)
        size = min(CANDLE_MINUTES[cfg["entry"]["candle"]] for cfg in request.setups.values())
        #: Signals may come from larger candles; exits are judged on these.
        self.minutes = past_candles.WHOLE_DAY if request.kind == "swing" else 5 if size >= 5 else 1
        self.warm_up = SWING_WARM_UP_DAYS if request.kind == "swing" else WARM_UP_DAYS

    def progress(self, stage: str, done: int = 0, total: int = 0) -> None:
        if not trade_setups_db.note_progress(self.test_id, stage, done, total):
            raise _Stopped

    def _load_candles(self, spans: Mapping[str, tuple[date, date]]) -> dict[str, Candles]:
        found: dict[str, Candles] = {}
        for index, (symbol, (first, last)) in enumerate(spans.items()):
            self.progress("Downloading past prices", index, len(spans))
            candles = past_candles.load(
                ("NSE", symbol, self.minutes),
                first - timedelta(days=self.warm_up),
                last,
                self.api_key,
            )
            if candles is not None:
                found[symbol] = candles
        missing = len(spans) - len(found)
        if missing > len(spans) * _MOST_MISSING:
            raise TestRefused(
                f"Your broker sent no past prices for {missing} of {len(spans)} stocks, so the "
                "result would mislead. Try again later, or choose fewer days."
            )
        return found

    def _chosen(
        self, days: Sequence[date], symbols: Sequence[str]
    ) -> tuple[dict[str, Candles], dict[date, list[simulate.Watched]]]:
        """Named stocks, watched every day for both sides."""
        listed = scan.listed_symbols("NSE", "symbol")
        unknown = [symbol for symbol in symbols if symbol not in listed]
        if unknown:
            raise TestRefused(f"NSE has no stock called {unknown[0]}. Check the spelling.")
        spans = dict.fromkeys(symbols, (days[0], days[-1]))
        candles = self._load_candles(spans)
        watched = [simulate.Watched(symbol, "both", MARKET_OPEN) for symbol in candles]
        return candles, dict.fromkeys(days, watched)

    def _filtered(
        self, days: Sequence[date]
    ) -> tuple[dict[str, Candles], dict[date, list[simulate.Watched]]]:
        """The stocks the saved Intraday Stocks filters would have listed each day."""
        config, _enabled = scan.settings_for(self.user_id)
        self.progress("Loading NSE's daily figures")
        with scan.claim("load") as won:
            if not won:
                raise TestRefused("OpenAlgo is loading or scanning stocks. Test again after it.")
            nse_daily.load_missing(now_ist(), len(days) + AVERAGE_DAYS, len(days))
            if config.on("delivery"):
                held = stock_filter_db.loaded_dates()
                delivery.load(
                    nse_daily.sessions_back_from(prev_trading_day(day), 1, held)[0] for day in days
                )
            scan.need_extras(config, ())
        loaded = stock_filter_db.loaded_dates()
        sessions = [day for day in days if loaded.get(day, 0) > 0]
        by_day = candidates(config, sessions, loaded)
        spans: dict[str, tuple[date, date]] = {}
        for day in sessions:
            for symbol in by_day[day]:
                spans[symbol] = (spans.get(symbol, (day, day))[0], day)
        if len(spans) > MOST_DOWNLOADS:
            raise TestRefused(
                f"Your filters could match {len(spans)} stocks over these days, which is too "
                "many to download. Test fewer days, or turn on Day change or a higher Market cap."
            )
        candles = self._load_candles(spans)
        self.progress("Making each day's list")
        return candles, {day: watch_list(config, day, by_day[day], candles) for day in sessions}

    def _nifty(self, days: Sequence[date]) -> dict[int, bool]:
        """Whether NIFTY was above its last close at each candle's close."""
        if not any(cfg["entry"]["with_nifty"] for cfg in self.request.setups.values()):
            return {}
        candles = past_candles.load(
            (*NIFTY, self.minutes), days[0] - timedelta(days=10), days[-1], self.api_key
        )
        if candles is None:
            raise TestRefused("Your broker sent no past prices for NIFTY. Try again later.")
        return nifty_up(candles)

    def _stocks_of(
        self, setup: Mapping[str, Any], days: Sequence[date], known: dict[Any, Any]
    ) -> tuple[dict[str, Candles], dict[date, list[simulate.Watched]]]:
        """A setup's candles and daily lists; setups that share their stocks share these."""
        entry = setup["entry"]
        symbols = self.request.symbols or (
            tuple(split_symbols(entry["symbols"])) if entry["stocks"] == "chosen" else ()
        )
        if not symbols and self.request.kind == "swing":
            raise TestRefused("Name the stocks for a swing test, here or in the setup.")
        if symbols not in known:
            known[symbols] = self._chosen(days, symbols) if symbols else self._filtered(days)
        found: tuple[dict[str, Candles], dict[date, list[simulate.Watched]]] = known[symbols]
        return found

    def run(self) -> dict[str, Any]:
        days = _trading_days(self.request.days, now_ist())
        nifty = self._nifty(days)
        charge_for = _charges(self.request.kind)
        found: list[dict[str, Any]] = []
        known: dict[Any, Any] = {}
        counts: list[int] = []
        all_listed: set[str] = set()
        tested = 0
        for name, setup in self.request.setups.items():
            candles, lists = self._stocks_of(setup, days, known)
            listed = {stock.symbol for watched in lists.values() for stock in watched}
            all_listed |= listed
            tested = max(tested, len(lists))
            counts = [len(watched) for watched in lists.values()]
            self.progress(f"Testing {name}"[:80])
            stocks = {}
            for symbol in listed:
                stocks[symbol] = simulate.prepare(setup, candles[symbol])
                time.sleep(0)  # Lets other requests run between two stocks.
            walk = simulate.Walk(setup, stocks, charge_for, self.request.worse_pct, nifty)
            for day, watched in lists.items():
                walk.day(_day_number(day), watched)
                time.sleep(0)
            walk.finish(_day_number(days[-1]))
            numbers = [_day_number(day) for day in lists]
            summary = results.summarise(walk.trades, numbers, walk.ended, walk.missed)
            found.append({"name": name, **summary})
        return {
            "from": days[0].isoformat(),
            "to": days[-1].isoformat(),
            "days": tested,
            "listed": counts,
            "stocks": len(all_listed),
            "setups": found,
        }


def nifty_up(candles: Candles) -> dict[int, bool]:
    """Whether an index closed each candle above its last day's close. A first day is left out."""
    from services.trade_setups.rules import previous_day

    last_close = previous_day(candles)[2]
    return {
        int(moment): bool(close > last)
        for moment, close, last in zip(candles.time, candles.close, last_close, strict=True)
        if not np.isnan(last)
    }


def _charges(kind: str) -> simulate.ChargeFor:
    """Intraday or delivery share charges under the trader's saved brokerage plan, read once."""
    from decimal import Decimal

    from sandbox.charge_manager import brokerage_plan
    from sandbox.charges import compute_charges

    segment = "equity_delivery" if kind == "swing" else "equity_intraday"
    _enabled, flat, percent = brokerage_plan(segment)

    def charge_for(action: str, value: float) -> float:
        note = compute_charges(segment, "NSE", action, Decimal(str(round(value, 2))), flat, percent)
        return float(note.total)

    return charge_for


def _refusal(error: Exception) -> str:
    known: Iterable[type[Exception]] = (
        TestRefused,
        past_candles.CandlesUnavailable,
        nse_daily.NseDataError,
        scan.ScanError,
        FilterConfigError,
    )
    if isinstance(error, tuple(known)):
        return str(error)
    logger.exception("A past test failed")
    return "The test stopped because of a fault in OpenAlgo. The details are in its error log."


def run(test_id: int, user_id: str, request: TestRequest) -> None:
    """Do a test and store how it ended. Runs on a scheduler thread."""
    try:
        try:
            result = _Job(test_id, user_id, request).run()
        except _Stopped:
            return
        except Exception as error:  # noqa: BLE001 - _refusal logs what the trader is not told
            trade_setups_db.finish_test(
                test_id, "failed", stored(now_ist()), problem=_refusal(error)
            )
            return
        trade_setups_db.finish_test(test_id, "done", stored(now_ist()), result=result)
        trade_setups_db.drop_old_tests(user_id)
        trade_setups_db.drop_old_candles()
    except Exception:
        logger.exception("A past test's result could not be saved")
    finally:
        remove_all_scoped_sessions()


def end_interrupted() -> None:
    """Called when OpenAlgo starts: a test still marked running was cut off by the restart."""
    trade_setups_db.end_interrupted_tests(stored(now_ist()))


def start(user_id: str, request: TestRequest) -> int | None:
    """Begin a test. Returns its id, or None while another is running."""
    from services.strategy_module import scheduler

    test_id = trade_setups_db.begin_test(user_id, request.to_dict(), stored(now_ist()))
    if test_id is None:
        return None
    try:
        scheduler.start().add_job(
            run,
            args=(test_id, user_id, request),
            id=f"trade-setups:test:{test_id}",
            name="Past test",
        )
    except Exception:
        trade_setups_db.finish_test(
            test_id, "failed", stored(now_ist()), problem="The test could not start. Try again."
        )
        raise
    return test_id
