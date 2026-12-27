"""A past test: picks each day's stocks, loads their candles, walks the days, stores the result.

A day's list is made from what was known at the time: NSE's figures of the days
before it, and that day's own candles up to the minute of each scan. The day's
high and low are used only to leave out stocks that could not have passed at
any minute, which saves downloads and changes no list.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np

from database import stock_filter_db, trade_setups_db
from services.risk.day_limits import DayEnd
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
from services.trade_desk import settings as desk_settings
from services.trade_setups import comparison, keeping, past_candles, results, simulate
from services.trade_setups.data_check import NseDay, Problem, check_day, session_minutes, volume_off
from services.trade_setups.replay import story
from services.trade_setups.rules import MARKET_OPEN, Candles, larger
from services.trade_setups.settings import (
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
MOST_REPLAY_DAYS = 5
#: A swing replay goes on a day at a time, so it can hold more of them.
MOST_REPLAY_SWING_DAYS = 60
#: Fewer days than this leave too few to keep apart when entry rules are compared.
FEWEST_COMPARED_DAYS = 30
#: A swing test reads one candle a day, so it can go back further.
MOST_SWING_DAYS = 500
MOST_SETUPS = 4
#: More stocks than this would take over an hour to download from most brokers.
MOST_DOWNLOADS = 900

#: Calendar days of candles before the first day tested, for averages to settle.
WARM_UP_DAYS = 50
SWING_WARM_UP_DAYS = 300

#: More missing stocks than this and the result would mislead.
MOST_MISSING = 0.10

NIFTY = ("NSE_INDEX", "NIFTY")
_EPOCH = date(1970, 1, 1)
_LIST_MINUTES = 5
#: Stocks and days left out that a result names one by one.
_MOST_NAMED = 100
#: Rules that decide by volume.
_BY_VOLUME = frozenset({"volume", "vwap"})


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
    #: The last day to test, or None for the last one that is over.
    last_day: date | None = None
    #: Whether each day is told minute by minute.
    replay: bool = False
    #: Whether the one setup is tried with every entry rule.
    compare: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            # A list, because the server sorts the names of a JSON object.
            "setups": [{"name": name, "config": dict(cfg)} for name, cfg in self.setups.items()],
            "days": self.days,
            "symbols": list(self.symbols),
            "worse_pct": self.worse_pct,
            "kind": self.kind,
            "last_day": None if self.last_day is None else self.last_day.isoformat(),
            "replay": self.replay,
            "compare": self.compare,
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
    raw: Mapping[str, Any],
    setups: Mapping[str, Mapping[str, Any]],
    kind: str = "stock",
    now: datetime | None = None,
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
    replay, compare = raw.get("replay", False), raw.get("compare", False)
    if not isinstance(replay, bool) or not isinstance(compare, bool) or (replay and compare):
        raise SetupError("The request could not be read. Reload the page and try again.")
    longest = MOST_REPLAY_SWING_DAYS if kind == "swing" else MOST_REPLAY_DAYS
    if replay and days > longest:
        raise SetupError(f"A replay of these setups takes up to {longest} days.")
    if kind == "option" and compare:
        raise SetupError("Trying every entry rule is for stock setups.")
    if compare and (len(setups) != 1 or days < FEWEST_COMPARED_DAYS):
        raise SetupError(
            f"Choose one setup and at least {FEWEST_COMPARED_DAYS} trading days to try every "
            "entry rule."
        )
    last_day = _last_day(raw.get("last_day"), days, now or now_ist())
    symbols = parse_symbols(raw.get("symbols"))
    if kind == "option" and symbols:
        raise SetupError("An option setup trades the index it names, so no stocks can be chosen.")
    return TestRequest(setups, days, symbols, float(worse), kind, last_day, replay, compare)


def _last_day(raw: Any, days: int, now: datetime) -> date | None:
    """The day a test ends on, when the trader chose one."""
    if raw is None:
        return None
    try:
        day = date.fromisoformat(raw)
    except (TypeError, ValueError):
        raise SetupError("Choose the day again. It could not be read.") from None
    known = _trading_days(MOST_DAYS, now)
    if day not in known:
        raise SetupError(
            f"Choose a trading day that is over, from {known[0]:%d %b %Y} to {known[-1]:%d %b %Y}."
        )
    if known.index(day) + 1 < days:
        raise SetupError(f"There are not {days} trading days before that day to test.")
    return day


# --- Which days and stocks ---------------------------------------------------


def day_number(day: date) -> int:
    return (day - _EPOCH).days


def _trading_days(count: int, now: datetime, last: date | None = None) -> list[date]:
    """The ``count`` trading days up to ``last``, else up to the last one over, oldest first."""
    day = last or now.date()
    if last is None and (not is_trading_day(day) or now.hour < 16):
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
    number = day_number(day)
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


Stocks = tuple[dict[str, Candles], dict[date, list[simulate.Watched]]]


class Job:
    """One running test: its progress, and the steps in order."""

    def __init__(self, test_id: int, user_id: str, request: TestRequest) -> None:
        self.test_id = test_id
        self.user_id = user_id
        self.request = request
        self.api_key = scan.api_key_for(user_id)
        #: Signals may come from larger candles; an intraday trade is judged on these.
        self.minutes = past_candles.WHOLE_DAY if request.kind == "swing" else 1
        self.warm_up = SWING_WARM_UP_DAYS if request.kind == "swing" else WARM_UP_DAYS
        self.charge_for = charges(request.kind)
        self.last_day = self.first_day = now_ist().date()
        self._daily: dict[str, Candles | None] = {}
        self._months: dict[tuple[str, int, int], Candles | None] = {}
        #: Candles and daily lists by the stocks asked for, and the lists that passed the check.
        self._known: dict[tuple[str, ...], Stocks] = {}
        self._good: dict[tuple[tuple[str, ...], bool], dict[date, list[simulate.Watched]]] = {}
        #: What the result cannot know: ``pe`` or ``fno``.
        self.cautions: list[str] = []
        self.checks = Checks()

    def progress(self, stage: str, done: int = 0, total: int = 0) -> None:
        if not trade_setups_db.note_progress(self.test_id, stage, done, total):
            raise _Stopped

    def _load_candles(
        self,
        spans: Mapping[str, tuple[date, date]],
        keep: Callable[[Candles], Candles] | None = None,
    ) -> dict[str, Candles]:
        """Each stock's candles, or what ``keep`` makes of them."""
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
                found[symbol] = candles if keep is None else keep(candles)
        missing = len(spans) - len(found)
        if missing > len(spans) * MOST_MISSING:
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
        self.cautions = [
            name for name, used in (("pe", "pe"), ("fno", "fno_only")) if config.on(used)
        ]
        self.progress("Loading NSE's daily figures")
        with scan.claim("load") as won:
            if not won:
                raise TestRefused("OpenAlgo is loading or scanning stocks. Test again after it.")
            back = sum(day >= days[0] for day in _trading_days(MOST_DAYS, now_ist()))
            nse_daily.load_missing(now_ist(), back + AVERAGE_DAYS, back)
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
        # The filters look every few minutes, so 5-minute candles make the same list in less memory.
        candles = self._load_candles(spans, lambda small: larger(small, _LIST_MINUTES)[0])
        self.progress("Making each day's list")
        lists = {day: watch_list(config, day, by_day[day], candles) for day in sessions}
        listed = {stock.symbol for watched in lists.values() for stock in watched}
        # Saved by now, so nothing is downloaded twice.
        return self._load_candles({symbol: spans[symbol] for symbol in listed}), lists

    def _nifty(self, days: Sequence[date]) -> dict[int, bool]:
        """Whether NIFTY was above its last close at each candle's close."""
        if not any(cfg["entry"].get("with_nifty") for cfg in self.request.setups.values()):
            return {}
        candles = past_candles.load(
            (*NIFTY, self.minutes), days[0] - timedelta(days=10), days[-1], self.api_key
        )
        if candles is None:
            raise TestRefused("Your broker sent no past prices for NIFTY. Try again later.")
        return nifty_up(candles)

    def _stocks_of(
        self, setup: Mapping[str, Any], days: Sequence[date], checks: Checks, by_volume: bool
    ) -> Stocks:
        """A setup's candles and daily lists; setups that share their stocks share these."""
        entry = setup["entry"]
        symbols = self.request.symbols or (
            tuple(split_symbols(entry["symbols"])) if entry["stocks"] == "chosen" else ()
        )
        if not symbols and self.request.kind == "swing":
            raise TestRefused("Name the stocks for a swing test, here or in the setup.")
        if symbols not in self._known:
            self._known[symbols] = self._chosen(days, symbols) if symbols else self._filtered(days)
        candles, lists = self._known[symbols]
        if (symbols, by_volume) not in self._good:
            self._good[symbols, by_volume] = self._checked(candles, lists, checks, by_volume)
        return candles, self._good[symbols, by_volume]

    def _nse_days(self, days: Sequence[date]) -> dict[date, dict[str, NseDay]]:
        """NSE's own figures for the days tested, as far as they can be had."""
        self.progress("Loading NSE's daily figures")
        # Counted back from today, as the files are loaded, so a chosen earlier day is among them.
        recent = _trading_days(MOST_DAYS, now_ist())
        wanted = sum(day >= days[0] for day in recent)
        try:
            with scan.claim("load") as won:
                if won:
                    nse_daily.load_missing(now_ist(), wanted, wanted)
        except nse_daily.NseDataError as error:
            # The result says how many days could not be checked.
            logger.warning("Past prices are not all checked against NSE: %s", error)
        return {day: nse_day(day) for day in days}

    def _checked(
        self,
        candles: Mapping[str, Candles],
        lists: Mapping[date, list[simulate.Watched]],
        checks: Checks,
        by_volume: bool,
    ) -> dict[date, list[simulate.Watched]]:
        """Each day's list without the stocks whose prices do not agree with NSE's."""
        truth = self._nse_days(list(lists))
        good = {}
        for day, watched in lists.items():
            parts = {
                stock.symbol: past_candles.between(candles[stock.symbol], day, day)
                for stock in watched
            }
            times = [part.time for part in parts.values() if len(part)]
            session = session_minutes(np.concatenate(times)) if times else 0
            good[day] = [
                stock
                for stock in watched
                if checks.passes(
                    (stock.symbol, day),
                    parts[stock.symbol],
                    truth[day].get(stock.symbol),
                    session,
                    by_volume,
                )
            ]
        if self.request.kind == "swing":
            # A swing trade spans days, so one wrong day spoils the stock.
            wrong = {row["symbol"] for row in checks.left_out}
            good = {
                day: [stock for stock in watched if stock.symbol not in wrong]
                for day, watched in good.items()
            }
        checks.judge()
        return good

    def _inside(self, symbol: str, day: int) -> Candles | None:
        """A day of a trade held for days in smaller candles, downloaded only while it is open."""
        when = _EPOCH + timedelta(days=day)
        month = (symbol, when.year, when.month)
        if month not in self._months:
            first = when.replace(day=1)
            size = _LIST_MINUTES if self.request.kind == "swing" else self.minutes
            last = (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)
            self.progress(f"Reading {symbol}'s prices within the day"[:80])
            self._months[month] = past_candles.load(
                ("NSE", symbol, size), first, min(last, self.last_day), self.api_key
            )
        found = self._months[month]
        return None if found is None else past_candles.between(found, when, when)

    def _prepare(
        self,
        setup: Mapping[str, Any],
        candles: Mapping[str, Candles],
        lists: Mapping[date, list[simulate.Watched]],
        nifty: Mapping[int, bool],
    ) -> Ready:
        """A setup with its stocks prepared, ready to trade the days."""
        swing = self.request.kind == "swing"
        most = setup["entry"].get("most_stocks")
        watched_on: dict[str, set[int]] = {}
        for day, watched in lists.items():
            for stock in watched[:most]:
                watched_on.setdefault(stock.symbol, set()).add(day_number(day))
        stocks = {}
        for symbol, days in watched_on.items():
            stocks[symbol] = simulate.for_days(setup, candles[symbol], None if swing else days)
            time.sleep(0)  # Lets other requests run between two stocks.
        return Ready(setup, stocks, lists, nifty)

    def _daily_up(self, symbol: str, day: int) -> bool | None:
        """Whether a stock's daily Supertrend was up before a day began."""
        if symbol not in self._daily:
            first = self.first_day - timedelta(days=SWING_WARM_UP_DAYS)
            whole = ("NSE", symbol, past_candles.WHOLE_DAY)
            self.progress(f"Reading {symbol}'s daily prices"[:80])
            self._daily[symbol] = past_candles.load(whole, first, self.last_day, self.api_key)
        candles = self._daily[symbol]
        if candles is None:
            return None
        before = _EPOCH + timedelta(days=day - 1)
        return keeping.daily_up(past_candles.between(candles, _EPOCH, before))

    def _kept_day(self, symbol: str, day: int) -> Candles | None:
        """A kept trade's stock on a later day, unless its prices do not agree with NSE's."""
        found = self._inside(symbol, day)
        if found is None or not len(found):
            return None
        truth = nse_day(_EPOCH + timedelta(days=day)).get(symbol)
        wrong = truth is not None and check_day(found, truth, session_minutes(found.time), False)
        return None if wrong else found

    def _shared(self) -> simulate.Shared:
        """The money, open trades and loss limit the section's running setups share."""
        config = desk_settings.load(self.user_id)
        section = desk_settings.section(config, self.request.kind)
        return simulate.Shared(section.money, section.most_open, desk_settings.day_loss(config))

    def _walk(self, ready: Ready, shared: simulate.Shared) -> simulate.Walk:
        delivery = simulate.Delivery(charges("swing"), self._daily_up, self._kept_day)
        return simulate.Walk(
            ready.setup,
            ready.stocks,
            self.charge_for,
            self.request.worse_pct,
            ready.nifty,
            shared,
            self._inside if self.request.kind == "swing" else None,
            delivery if keeping.settings_of(ready.setup) else None,
        )

    def _trade(self, ready: Sequence[Ready], days: Sequence[date]) -> list[simulate.Walk]:
        """Trade the days with these setups side by side, under the limits they share."""
        shared = self._shared()
        walks = [self._walk(each, shared) for each in ready]
        for day in days:
            listed = zip(walks, ready, strict=True)
            simulate.together(
                [(walk, each.lists[day]) for walk, each in listed if day in each.lists],
                day_number(day),
            )
            time.sleep(0)
        for walk in walks:
            walk.finish(day_number(self.last_day))
        return walks

    def _story(
        self, walks: Mapping[str, simulate.Walk], prepared: Sequence[Ready], days: Sequence[int]
    ) -> dict[str, Any]:
        """Each day's events, for a replay only: a long test would hold very many."""
        if not self.request.replay:
            return {}
        lists: dict[int, dict[str, simulate.Watched]] = {}
        for each in prepared:
            most = each.setup["entry"].get("most_stocks")
            for day, watched in each.lists.items():
                seen = lists.setdefault(day_number(day), {})
                for stock in watched[:most]:
                    seen.setdefault(stock.symbol, stock)
        listed = {day: list(stocks.values()) for day, stocks in lists.items()}
        return {"replay": story(walks, listed, days)}

    def _together(self, prepared: Sequence[Ready]) -> dict[str, Any]:
        """What the setups make when they run at once and share the section's limits."""
        days = sorted({day for each in prepared for day in each.lists})
        trades, missed, ended = [], Counter[str](), dict[int, str]()
        walks = dict(zip(self.request.setups, self._trade(prepared, days), strict=True))
        for name, walk in walks.items():
            trades += [{**trade, "setup": name} for trade in walk.trades]
            missed.update(walk.missed)
            # Only a limit they share ends the day for all of them.
            ended |= {day: why for day, why in walk.ended.items() if why == DayEnd.TOTAL.value}
        numbers = [day_number(day) for day in days]
        told = self._story(walks, prepared, numbers)
        return {**results.summarise(trades, numbers, ended, missed), **told}

    def _compare(self, days: Sequence[date]) -> dict[str, Any]:
        """The one setup with every entry rule, each trading the same days alone."""
        ((_name, setup),) = self.request.setups.items()
        nifty = self._nifty(days)
        checks = self.checks
        tried, untried = [], []
        stocks: set[str] = set()
        tested = rough = 0
        for variant in comparison.variants(setup, self.request.kind):
            problem = variant.problem
            if variant.setup is not None:
                by_volume = _reads_volume([variant.setup])
                # A rule that reads volume needs a stricter check, which must not fail the others.
                own = Checks() if by_volume and not _reads_volume([setup]) else checks
                try:
                    candles, lists = self._stocks_of(variant.setup, days, own, by_volume)
                except TestRefused as error:
                    if own is checks:
                        raise
                    problem = str(error)
            if variant.setup is None or problem is not None:
                untried.append({"name": variant.name, "problem": problem})
                continue
            self.progress(f"Testing {variant.name}"[:80])
            ready = self._prepare(variant.setup, candles, lists, nifty)
            (walk,) = self._trade([ready], list(lists))
            tried.append(comparison.judge(variant, walk.trades, [day_number(day) for day in lists]))
            stocks |= {stock.symbol for watched in lists.values() for stock in watched}
            tested = max(tested, len(lists))
            rough += walk.rough
        return {
            "from": days[0].isoformat(),
            "to": days[-1].isoformat(),
            "days": tested,
            "stocks": len(stocks),
            "setups": [],
            "compared": {"rules": comparison.ranked(tried), "untried": untried},
            "checks": {**checks.to_dict(), "rough": rough},
            "cautions": self.cautions,
        }

    def run(self) -> dict[str, Any]:
        days = _trading_days(self.request.days, now_ist(), self.request.last_day)
        self.first_day, self.last_day = days[0], days[-1]
        if self.request.compare:
            return self._compare(days)
        nifty = self._nifty(days)
        found: list[dict[str, Any]] = []
        checks = self.checks
        by_volume = _reads_volume(self.request.setups.values())
        counts: list[int] = []
        all_listed: set[str] = set()
        tested = rough = 0
        prepared: list[Ready] = []
        for name, setup in self.request.setups.items():
            candles, lists = self._stocks_of(setup, days, checks, by_volume)
            all_listed |= {stock.symbol for watched in lists.values() for stock in watched}
            tested = max(tested, len(lists))
            counts = [len(watched) for watched in lists.values()]
            self.progress(f"Testing {name}"[:80])
            prepared.append(self._prepare(setup, candles, lists, nifty))
            (walk,) = self._trade(prepared[-1:], list(lists))
            rough += walk.rough
            numbers = [day_number(day) for day in lists]
            summary = results.summarise(walk.trades, numbers, walk.ended, walk.missed)
            told = self._story({name: walk}, prepared[-1:], numbers)
            found.append({"name": name, **summary, **told})
        together = None
        if len(prepared) > 1:
            self.progress("Testing the setups together")
            together = self._together(prepared)
        shared = self._shared()
        return {
            "account": {
                "money": shared.money,
                "most_open": shared.most_open,
                "loss": shared.loss,
            },
            "together": together,
            "from": days[0].isoformat(),
            "to": days[-1].isoformat(),
            "days": tested,
            "listed": counts,
            "stocks": len(all_listed),
            "setups": found,
            "checks": {**checks.to_dict(), "rough": rough},
            "cautions": self.cautions,
        }


def _reads_volume(setups: Iterable[Mapping[str, Any]]) -> bool:
    """Whether any rule of these setups needs volume to be right."""
    return any(
        rule["rule"] in _BY_VOLUME
        for setup in setups
        for rule in (setup["entry"]["trigger"], *setup["entry"]["confirmations"])
    )


@dataclass(frozen=True, slots=True)
class Ready:
    """One setup with its stocks and each day's list."""

    setup: Mapping[str, Any]
    stocks: Mapping[str, simulate.Prepared]
    lists: Mapping[date, list[simulate.Watched]]
    nifty: Mapping[int, bool]


class Checks:
    """How many stock-days were compared with NSE's file, and those left out."""

    def __init__(self) -> None:
        self.checked = self.unchecked = self.volume_off = 0
        self.left_out: list[dict[str, Any]] = []
        #: Whole days left out of an option test, and why.
        self.days_left_out: list[dict[str, str]] = []

    def passes(
        self,
        stock_day: tuple[str, date],
        candles: Candles,
        truth: NseDay | None,
        session: int,
        by_volume: bool,
    ) -> bool:
        """Judge one stock on one day. One NSE's file does not have is used, and counted apart."""
        if truth is None:
            self.unchecked += 1
            return True
        self.checked += 1
        problem = check_day(candles, truth, session, by_volume)
        if problem is not None:
            self.leave_out(stock_day, problem)
            return False
        self.volume_off += volume_off(candles, truth)
        return True

    def leave_out(self, stock_day: tuple[str, date], problem: Problem) -> None:
        symbol, day = stock_day
        self.left_out.append({"symbol": symbol, "date": day.isoformat(), **problem.to_dict()})

    def judge(self) -> None:
        """Refuse a result that rests on too many wrong prices."""
        if len(self.left_out) > self.checked * MOST_MISSING:
            first = self.left_out[0]
            raise TestRefused(
                f"Your broker's past prices differ from NSE's for {len(self.left_out)} of "
                f"{self.checked} stock days, first {first['symbol']} on {first['date']}, so the "
                "result would mislead. Try other days or stocks."
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "checked": self.checked,
            "unchecked": self.unchecked,
            "volume_off": self.volume_off,
            "left_out": self.left_out[:_MOST_NAMED],
            "left_out_count": len(self.left_out),
            "days_left_out": self.days_left_out,
        }


def nse_day(day: date) -> dict[str, NseDay]:
    """Every share NSE's file has for a day, empty when that file is not loaded."""
    ranges = stock_filter_db.ranges_on(day)
    return {
        row.symbol: NseDay(*ranges[row.symbol], row.close, row.volume, row.traded_value)
        for row in stock_filter_db.shares_on(day)
        if row.symbol in ranges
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


_SEGMENTS = {"stock": "equity_intraday", "swing": "equity_delivery", "option": "fno_options"}


def charges(kind: str) -> simulate.ChargeFor:
    """Intraday share, delivery or option charges under the trader's saved brokerage plan, read once."""
    from decimal import Decimal

    from sandbox.charge_manager import brokerage_plan
    from sandbox.charges import compute_charges

    segment = _SEGMENTS[kind]
    exchange = "NFO" if kind == "option" else "NSE"
    _enabled, flat, percent = brokerage_plan(segment)

    def charge_for(action: str, value: float) -> float:
        note = compute_charges(
            segment, exchange, action, Decimal(str(round(value, 2))), flat, percent
        )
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


def _job(test_id: int, user_id: str, request: TestRequest) -> Job:
    if request.kind == "option":
        from services.trade_setups.option_test import OptionJob

        return OptionJob(test_id, user_id, request)
    return Job(test_id, user_id, request)


def run(test_id: int, user_id: str, request: TestRequest) -> None:
    """Do a test and store how it ended. Runs on a scheduler thread."""
    try:
        try:
            result = _job(test_id, user_id, request).run()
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
