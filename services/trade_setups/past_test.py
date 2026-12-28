"""A past test: picks each day's stocks, loads their candles, walks the days, stores the result.

A day's list is made from what was known at the time: NSE's figures of the days
before it, and that day's own candles up to the minute of each scan. The day's
high and low are used only to leave out stocks that could not have passed at
any minute, which saves downloads and changes no list.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
from apscheduler.triggers.date import DateTrigger

from database import stock_filter_db, trade_setups_db
from services.risk.day_limits import DayEnd
from services.stock_filter import delivery, nse_daily, price_bands, scan, swing
from services.stock_filter.clock import now_ist, stored
from services.stock_filter.filters import FilterConfig, FilterConfigError, days_back
from services.trade_desk import settings as desk_settings
from services.trade_setups import (
    comparison,
    day_lists,
    improving,
    keeping,
    lessons,
    past_candles,
    results,
    simulate,
)
from services.trade_setups import request as asked
from services.trade_setups.cost import charges
from services.trade_setups.data_check import check_day, session_minutes
from services.trade_setups.nse_checks import Checks, TestRefused, Truth
from services.trade_setups.replay import story
from services.trade_setups.request import MOST_DAYS, TestRequest, day_number, trading_days
from services.trade_setups.rules import MARKET_OPEN, Candles, larger
from services.trade_setups.settings import SetupError, split_symbols
from utils import stream_registry
from utils.db_sessions import remove_all_scoped_sessions
from utils.logging import get_logger
from utils.trading_calendar import prev_trading_day

logger = get_logger(__name__)

#: More stocks than this would take a whole night to download from most brokers.
MOST_DOWNLOADS = 2500

#: Calendar days of candles before the first day tested, for averages to settle.
WARM_UP_DAYS = 50
SWING_WARM_UP_DAYS = 300

#: More stocks than this left out for missing or wrong prices and the result would mislead: of
#: those the filters find, and of the few a trader names, who can see which are gone.
MOST_LEFT_OUT = 0.25
MOST_NAMED_LEFT_OUT = 0.5
#: Stock days compared with NSE before a download that mostly gives wrong prices is given up.
_ENOUGH_CHECKED = 40

#: How long a test that lost the broker waits before it goes on, and how often it tries.
_TRY_AGAIN_AFTER = timedelta(minutes=10)
_MOST_TRIES = 200
#: Restarts of OpenAlgo a test goes on after. More than this and the test may be what stops it.
_MOST_RESTARTS = 5

NIFTY = ("NSE_INDEX", "NIFTY")
_EPOCH = date(1970, 1, 1)
_LIST_MINUTES = 5
#: Rules that decide by volume.
_BY_VOLUME = frozenset({"volume", "vwap"})


class _Stopped(Exception):
    """The trader stopped the test, or OpenAlgo is stopping and will go on with it later."""


# --- The job -----------------------------------------------------------------


Lists = dict[date, list[simulate.Watched]]
Stocks = tuple[Mapping[str, Candles], Lists]


class SavedCandles(Mapping[str, Candles]):
    """Downloaded candles, read back one stock at a time, so a long test fits in memory."""

    def __init__(self, symbols: Iterable[str], read: Callable[[str], Candles | None]) -> None:
        self.symbols = tuple(symbols)
        self.read = read

    def __getitem__(self, symbol: str) -> Candles:
        candles = self.read(symbol)
        if candles is None:
            raise TestRefused(f"The saved prices of {symbol} are gone. Run the test again.")
        return candles

    def __iter__(self) -> Iterator[str]:
        return iter(self.symbols)

    def __len__(self) -> int:
        return len(self.symbols)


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
        self._good: dict[tuple[tuple[str, ...], bool], Lists] = {}
        #: What the result cannot know: ``pe`` or ``fno``.
        self.cautions: list[str] = []
        self.checks = Checks()
        self.truth = Truth(self.last_day)
        self._bands: dict[str, float] | None = None
        #: Whether NIFTY was up at each candle, once a tried change asks.
        self._market: dict[int, bool] = {}

    def progress(self, stage: str, done: int = 0, total: int = 0) -> None:
        # OpenAlgo waits for its jobs to end, and a test may have an hour of prices to download.
        if stream_registry.should_stop():
            raise _Stopped
        if not trade_setups_db.note_progress(self.test_id, stage, done, total):
            raise _Stopped

    def _read(self, symbol: str, first: date, last: date) -> Candles | None:
        """A stock's candles for some days and those before them that settle the averages."""
        since = first - timedelta(days=self.warm_up)
        return past_candles.load(("NSE", symbol, self.minutes), since, last, self.api_key)

    def _download(
        self,
        spans: Mapping[str, tuple[date, date]],
        look: Callable[[str, Candles], None],
        most_missing: float,
    ) -> list[str]:
        """Show ``look`` each stock's candles, one stock at a time. Returns the stocks that had some."""
        waiting, found = list(spans), []
        # A broker that fails for a moment is asked once more at the end.
        for last_try in (False, True):
            missing = []
            for index, symbol in enumerate(waiting):
                done = len(spans) - len(waiting) + index
                self.progress("Downloading past prices", done, len(spans))
                candles = self._read(symbol, *spans[symbol])
                if candles is None:
                    missing.append(symbol)
                    continue
                look(symbol, candles)
                found.append(symbol)
                time.sleep(0)  # Lets other requests run between two stocks.
            waiting = missing
            if not waiting or last_try:
                break
        if len(waiting) > len(spans) * most_missing:
            raise TestRefused(
                f"Your broker sent no past prices for {len(waiting)} of {len(spans)} stocks, so "
                "the result would mislead. Try again later, or choose fewer days."
            )
        self.checks.no_prices += waiting
        return found

    def _chosen(self, days: Sequence[date], symbols: Sequence[str]) -> Stocks:
        """Named stocks, watched every day for both sides."""
        listed = scan.listed_symbols("NSE", "symbol")
        unknown = [symbol for symbol in symbols if symbol not in listed]
        if unknown:
            raise TestRefused(f"NSE has no stock called {unknown[0]}. Check the spelling.")
        candles: dict[str, Candles] = {}
        spans = dict.fromkeys(symbols, (days[0], days[-1]))
        self._download(spans, candles.__setitem__, MOST_NAMED_LEFT_OUT)
        watched = [simulate.Watched(symbol, "both", MARKET_OPEN) for symbol in candles]
        return candles, dict.fromkeys(days, watched)

    def _caution(self, config: FilterConfig) -> None:
        self.cautions = [
            name for name, used in (("pe", "pe"), ("fno", "fno_only")) if config.on(used)
        ]

    def _swing_filtered(self, days: Sequence[date]) -> Stocks:
        """The stocks the saved swing filters find at each day's close.

        They are the next morning's list, and a swing setup reads its signals at the close.
        """
        if len(days) > MOST_DAYS:
            raise TestRefused(
                f"Your swing filters can be tested on up to {MOST_DAYS} trading days. Choose fewer "
                "days, or name the stocks."
            )
        config, _enabled = scan.settings_for(self.user_id, "swing")
        self._caution(config)
        self.progress("Loading NSE's daily figures")
        with scan.claim("load") as won:
            if not won:
                raise TestRefused("OpenAlgo is loading or scanning stocks. Test again after it.")
            back = sum(day >= days[0] for day in trading_days(MOST_DAYS, now_ist()))
            loaded = swing.load_for(config, days, back)
        most = max(setup["entry"]["most_stocks"] for setup in self.request.setups.values())
        found: dict[date, list[str]] = {}
        sessions = [day for day in days if loaded.get(day, 0) > 0]
        for number, day in enumerate(sessions):
            self.progress("Finding each day's stocks", number, len(sessions))
            rows, _checked = swing.at_close(config, day, loaded)
            found[day] = [row["symbol"] for row in swing.strongest(config, rows)[:most]]
            time.sleep(0)  # Lets other requests run between two days.
        candles: dict[str, Candles] = {}
        symbols = dict.fromkeys(symbol for listed in found.values() for symbol in listed)
        spans = dict.fromkeys(symbols, (days[0], days[-1]))
        self._download(spans, candles.__setitem__, MOST_LEFT_OUT)
        return candles, {
            day: [
                simulate.Watched(symbol, "buy", MARKET_OPEN)
                for symbol in listed
                if symbol in candles
            ]
            for day, listed in found.items()
        }

    def _filtered(self, days: Sequence[date]) -> Stocks:
        """The stocks the saved intraday filters would have listed each day."""
        config, _enabled = scan.settings_for(self.user_id)
        self._caution(config)
        self.progress("Loading NSE's daily figures")
        with scan.claim("load") as won:
            if not won:
                raise TestRefused("OpenAlgo is loading or scanning stocks. Test again after it.")
            back = sum(day >= days[0] for day in trading_days(MOST_DAYS, now_ist()))
            nse_daily.load_missing(now_ist(), back + days_back(config), back)
            if config.on("delivery"):
                held = stock_filter_db.loaded_dates()
                delivery.load(
                    nse_daily.sessions_back_from(prev_trading_day(day), 1, held)[0] for day in days
                )
            scan.need_extras(config, ())
        loaded = stock_filter_db.loaded_dates()
        sessions = [day for day in days if loaded.get(day, 0) > 0]
        by_day = day_lists.candidates(config, sessions, loaded)
        spans: dict[str, tuple[date, date]] = {}
        for day in sessions:
            for symbol in by_day[day]:
                spans[symbol] = (spans.get(symbol, (day, day))[0], day)
        if len(spans) > MOST_DOWNLOADS:
            raise TestRefused(
                f"Your filters could match {len(spans)} stocks over these days, which is too "
                "many to download. Test fewer days, or turn on Day change or a higher Market cap."
            )
        lists = self._listed(config, by_day, spans)
        listed = [symbol for symbol in spans if any(symbol in day for day in lists.values())]
        # Saved by now, so nothing is downloaded twice.
        candles = SavedCandles(listed, lambda symbol: self._read(symbol, *spans[symbol]))
        return candles, {day: day_lists.in_order(joined) for day, joined in lists.items()}

    def _listed(
        self,
        config: FilterConfig,
        by_day: Mapping[date, Mapping[str, day_lists.Candidate]],
        spans: Mapping[str, tuple[date, date]],
    ) -> dict[date, dict[str, day_lists.Join]]:
        """When each stock would have joined each day's list, found as its prices arrive."""
        lists: dict[date, dict[str, day_lists.Join]] = {day: {} for day in by_day}
        checked = wrong = 0

        def look(symbol: str, small: Candles) -> None:
            nonlocal checked, wrong
            # The filters look every few minutes, so 5-minute candles make the same list sooner.
            candles = larger(small, _LIST_MINUTES)[0]
            for day, stocks in by_day.items():
                stock = stocks.get(symbol)
                if stock is None:
                    continue
                part = past_candles.between(small, day, day)
                truth, scale = self.truth.of(symbol, day, part)
                if truth is not None:
                    checked += 1
                    wrong += check_day(part, truth, 0, needs_volume=False) is not None
                joined = day_lists.joins_at(config, day, stock, candles, scale)
                if joined is not None:
                    lists[day][symbol] = joined
            if checked >= _ENOUGH_CHECKED and wrong > checked / 2:
                raise TestRefused(
                    f"Your broker's past prices differ from NSE's for {wrong} of the first "
                    f"{checked} stock days, so the test was stopped early. Choose other days."
                )

        self._download(spans, look, MOST_LEFT_OUT)
        return lists

    def _nifty(self, days: Sequence[date]) -> dict[int, bool]:
        """Whether NIFTY was above its last close at each candle's close."""
        if not any(cfg["entry"].get("with_nifty") for cfg in self.request.setups.values()):
            return {}
        return self._nifty_of(days)

    def _nifty_of(self, days: Sequence[date]) -> dict[int, bool]:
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
        if symbols not in self._known:
            listed = self._swing_filtered if self.request.kind == "swing" else self._filtered
            self._known[symbols] = self._chosen(days, symbols) if symbols else listed(days)
        candles, lists = self._known[symbols]
        if (symbols, by_volume) not in self._good:
            self._good[symbols, by_volume] = self._checked(candles, lists, checks, by_volume)
        return candles, self._good[symbols, by_volume]

    def _load_nse_days(self, first: date) -> None:
        """Load NSE's own figures for the days tested, as far as they can be had."""
        self.progress("Loading NSE's daily figures")
        # Counted back from today, as the files are loaded, so a chosen earlier day is among them.
        wanted = sum(day >= first for day in trading_days(MOST_DAYS, now_ist()))
        try:
            with scan.claim("load") as won:
                if won:
                    nse_daily.load_missing(now_ist(), wanted, wanted)
        except nse_daily.NseDataError as error:
            # The result says how many days could not be checked.
            logger.warning("Past prices are not all checked against NSE: %s", error)

    def _checked(
        self,
        candles: Mapping[str, Candles],
        lists: Mapping[date, list[simulate.Watched]],
        checks: Checks,
        by_volume: bool,
    ) -> dict[date, list[simulate.Watched]]:
        """Each day's list without the stocks whose prices do not agree with NSE's."""
        self._load_nse_days(min(lists))
        listed_on: dict[str, list[date]] = {}
        for day, watched in lists.items():
            for stock in watched:
                listed_on.setdefault(stock.symbol, []).append(day)
        parts: dict[tuple[str, date], Candles] = {}
        for symbol, days in listed_on.items():
            whole = candles[symbol]
            parts |= {(symbol, day): past_candles.between(whole, day, day) for day in days}
        good: Lists = {}
        for day, watched in lists.items():
            of_day = [parts[stock.symbol, day] for stock in watched]
            times = [part.time for part in of_day if len(part)]
            session = session_minutes(np.concatenate(times)) if times else 0
            good[day] = []
            for stock, part in zip(watched, of_day, strict=True):
                truth, scale = self.truth.of(stock.symbol, day, part)
                if checks.passes((stock.symbol, day), part, truth, session, by_volume):
                    good[day].append(stock)
                    checks.rescaled += scale != 1
        if self.request.kind == "swing":
            # A swing trade spans days, so one wrong day spoils the stock.
            wrong = {row["symbol"] for row in checks.left_out}
            good = {
                day: [stock for stock in watched if stock.symbol not in wrong]
                for day, watched in good.items()
            }
        checks.judge(MOST_NAMED_LEFT_OUT if self.request.symbols else MOST_LEFT_OUT)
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
            for stock in simulate.ever_watched(watched, most):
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
        truth, _scale = self.truth.of(symbol, _EPOCH + timedelta(days=day), found)
        wrong = truth is not None and check_day(found, truth, session_minutes(found.time), False)
        return None if wrong else found

    def _shared(self) -> simulate.Shared:
        """The money, open trades and loss limit the section's running setups share."""
        config = desk_settings.load(self.user_id)
        section = desk_settings.section(config, self.request.kind)
        loss, close = desk_settings.day_loss(config), config["total_close"]
        return simulate.Shared(section.money, section.most_open, loss, close)

    def _price_limits(self, setup: Mapping[str, Any]) -> dict[str, float]:
        """NSE's daily price limits, when a setup asks about them."""
        if not setup["entry"].get("near_limit_pct"):
            return {}
        if self._bands is None:
            self._bands = price_bands.current()
        if not self._bands:
            raise TestRefused(
                "NSE's list of daily price limits could not be loaded. Try again later, or set "
                "Skip a stock this close to its daily price limit to 0."
            )
        return self._bands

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
            self._price_limits(ready.setup),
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
                for stock in simulate.ever_watched(watched, most):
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

    def _studied(
        self, trades: Iterable[Mapping[str, Any]], candles: Mapping[str, Candles]
    ) -> list[dict[str, Any]]:
        """Each trade with how far it went and what it shows, read a stock at a time."""
        by_symbol: dict[str, list[Mapping[str, Any]]] = {}
        for trade in trades:
            by_symbol.setdefault(trade["symbol"], []).append(trade)
        found = []
        for symbol, own in by_symbol.items():
            whole = self._traded(symbol, own, candles)
            for trade in own:
                last = _EPOCH + timedelta(days=results.day_of({"entry_time": _closed(trade)}))
                first = _EPOCH + timedelta(days=results.day_of(trade))
                part = None if whole is None else past_candles.between(whole, first, last)
                found.append(lessons.study(trade, part))
            time.sleep(0)  # Lets other requests run between two stocks.
        return found

    def _traded(
        self, symbol: str, trades: Sequence[Mapping[str, Any]], candles: Mapping[str, Candles]
    ) -> Candles | None:
        """The candles of what was traded, over the days of its trades."""
        del trades
        return candles[symbol] if symbol in candles else None

    def _improve(self, days: Sequence[date]) -> dict[str, Any]:
        """The one setup as it is, then with each change its earlier trades speak for.

        The latest days are kept out of choosing the changes, so what they make there is news.
        """
        ((name, setup),) = self.request.setups.items()
        own_setup, kind = dict(setup), self.request.kind
        stocks: set[str] = set()
        rough = 0

        def trade(
            config: Mapping[str, Any], checks: Checks
        ) -> tuple[simulate.Walk, Mapping[str, Candles], list[int]]:
            nonlocal rough
            by_volume = _reads_volume([config])
            candles, lists = self._stocks_of(config, days, checks, by_volume)
            stocks.update(stock.symbol for watched in lists.values() for stock in watched)
            index = {}
            if config["entry"].get("with_nifty"):
                if not self._market:
                    self._market = self._nifty_of(days)
                index = self._market
            ready = self._prepare(config, candles, lists, index)
            (walk,) = self._trade([ready], list(lists))
            rough += walk.rough
            return walk, candles, [day_number(day) for day in lists]

        self.progress(f"Testing {name}"[:80])
        walk, candles, numbers = trade(own_setup, self.checks)
        studied = self._studied(walk.trades, candles)
        as_it_is = lessons.Suggestion("own", name, "", lambda config: config)
        own = improving.judged(as_it_is, own_setup, walk.trades, numbers)
        tried, untried = [], []

        def attempt(change: lessons.Suggestion) -> None:
            self.progress(f"Testing: {change.title}"[:80])
            try:
                config = lessons.changed(own_setup, kind, change)
                # A rule that reads volume needs a stricter check, which must not fail the others.
                stricter = _reads_volume([config]) and not _reads_volume([own_setup])
                found, _candles, counted = trade(config, Checks() if stricter else self.checks)
            except (SetupError, TestRefused) as error:
                untried.append({"name": change.title, "problem": str(error)})
                return
            tried.append(improving.judged(change, config, found.trades, counted, own))

        suggestions = lessons.suggest(own_setup, kind, improving.earlier(studied, numbers))
        for each in suggestions:
            attempt(each)
        helped = improving.worth_joining(suggestions, tried, own)
        if len(helped) > 1:
            attempt(lessons.together(helped))
        summary = results.summarise(studied, numbers, walk.ended, walk.missed)
        return {
            "from": days[0].isoformat(),
            "to": days[-1].isoformat(),
            "days": len(numbers),
            "stocks": len(stocks),
            "setups": [{"name": name, **summary}],
            "improved": {
                "own": own,
                "lessons": lessons.groups(studied),
                "tried": comparison.ranked(tried),
                "untried": untried,
            },
            "checks": {**self.checks.to_dict(), "rough": rough},
            "cautions": self.cautions,
        }

    def run(self) -> dict[str, Any]:
        days = trading_days(self.request.days, now_ist(), self.request.last_day)
        self.first_day, self.last_day = days[0], days[-1]
        if self.request.compare:
            return self._compare(days)
        if self.request.improve:
            return self._improve(days)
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
            self.progress("Testing the strategies together")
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


def _closed(trade: Mapping[str, Any]) -> int:
    return int(trade["exits"][-1]["time"])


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


def nifty_up(candles: Candles) -> dict[int, bool]:
    """Whether an index closed each candle above its last day's close. A first day is left out."""
    from services.trade_setups.rules import previous_day

    last_close = previous_day(candles)[2]
    return {
        int(moment): bool(close > last)
        for moment, close, last in zip(candles.time, candles.close, last_close, strict=True)
        if not np.isnan(last)
    }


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


def _go_on_later(test_id: int, user_id: str, request: TestRequest, tries: int) -> bool:
    """Try a test that lost the broker again in a while. What it downloaded is kept."""
    stage = "Waiting for your broker. Log in and it goes on."
    if tries >= _MOST_TRIES or not trade_setups_db.note_progress(test_id, stage, 0, 0):
        return False
    _schedule(test_id, user_id, request, tries + 1, now_ist() + _TRY_AGAIN_AFTER)
    return True


def _job(test_id: int, user_id: str, request: TestRequest) -> Job:
    if request.kind == "option":
        from services.trade_setups.option_test import OptionJob

        return OptionJob(test_id, user_id, request)
    return Job(test_id, user_id, request)


def run(test_id: int, user_id: str, request: TestRequest, tries: int = 0) -> None:
    """Do a test and store how it ended. Runs on a scheduler thread."""
    try:
        try:
            result = _job(test_id, user_id, request).run()
        except _Stopped:
            return
        except past_candles.CandlesUnavailable as error:
            if not _go_on_later(test_id, user_id, request, tries):
                trade_setups_db.finish_test(
                    test_id, "failed", stored(now_ist()), problem=str(error)
                )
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


def go_on_after_restart() -> None:
    """Called when OpenAlgo starts: a test the restart cut off goes on from what it had saved."""
    for test_id, user_id, saved in trade_setups_db.running_tests():
        try:
            restarts = trade_setups_db.count_restart(test_id)
            if restarts <= _MOST_RESTARTS:
                _schedule(test_id, user_id, asked.restored(saved))
                continue
        except Exception:
            logger.exception("A past test could not go on after a restart")
        trade_setups_db.finish_test(
            test_id,
            "failed",
            stored(now_ist()),
            problem="OpenAlgo was restarted during this test. Run it again.",
        )


def _schedule(
    test_id: int, user_id: str, request: TestRequest, tries: int = 0, at: datetime | None = None
) -> None:
    from services.strategy_module import scheduler

    scheduler.start().add_job(
        run,
        trigger=DateTrigger(run_date=at or now_ist()),
        args=(test_id, user_id, request, tries),
        id=f"trade-setups:test:{test_id}",
        name="Past test",
        replace_existing=True,
        misfire_grace_time=None,
    )


def start(user_id: str, request: TestRequest) -> int | None:
    """Begin a test. Returns its id, or None while another is running."""
    test_id = trade_setups_db.begin_test(user_id, request.to_dict(), stored(now_ist()))
    if test_id is None:
        return None
    try:
        _schedule(test_id, user_id, request)
    except Exception:
        trade_setups_db.finish_test(
            test_id, "failed", stored(now_ist()), problem="The test could not start. Try again."
        )
        raise
    return test_id
