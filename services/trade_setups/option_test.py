"""A past test of option setups: the index gives the signals, NSE's file the contracts.

A day is tested only when the contract that was right on it can still be priced.
Brokers drop a contract once it expires, so days before the last expiry are left
out, and named, unless their prices were saved in time.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np

from services.risk import Side
from services.stock_filter.clock import IST
from services.trade_desk import contracts
from services.trade_desk.contracts import NoContract
from services.trade_desk.market import Price
from services.trade_setups import option_days, past_candles, results, simulate
from services.trade_setups.data_check import Problem, check_option, session_minutes
from services.trade_setups.nse_checks import Checks, TestRefused
from services.trade_setups.option_days import Listed, OptionDay
from services.trade_setups.past_test import Job, Ready, Stocks
from services.trade_setups.request import TestRequest
from services.trade_setups.rules import MARKET_OPEN, Candles
from services.trade_setups.simulate_options import Chosen, OptionWalk

_NFO = "NFO"
_INDEX_EXCHANGE = "NSE_INDEX"
#: How far an index's last minute may be from NSE's closing value, in percent.
_INDEX_PCT = 0.5
#: Strikes each side of the first guess that are compared by price.
_BESIDE = 2
#: More signals than this without an option price and the result would mislead. One alone
#: beside trades that were made is only named in the result, because a short test has few signals.
MOST_MISSING = 0.10


class Contracts:
    """The options of one index as they were on each day, with their prices.

    Args:
        job: The running test, which downloads and reports.
        option: A setup's option settings.
    """

    def __init__(self, job: OptionJob, option: Mapping[str, Any]) -> None:
        self.job = job
        self.option = option

    def _strikes(self, day: OptionDay, kind: str, moment: datetime) -> Sequence[Listed]:
        expiry = contracts.choose_expiry(self.option["expiry"], day.expiries())
        if contracts.entry_is_over(self.option, expiry, moment):
            raise NoContract("It is past your last entry time for expiry day.")
        return day.contracts.get((expiry, kind), ())

    def _price_at(self, listed: Listed, day: date, moment: int) -> float | None:
        """What a contract cost at a moment: that minute's opening price, or its last one."""
        candles = self.job.option_candles(listed, day)
        if candles is None:
            return None
        place = int(np.searchsorted(candles.time, moment, side="right")) - 1
        if place < 0:
            return None
        same = int(candles.time[place]) == moment
        return float(candles.open[place] if same else candles.close[place])

    def _by_price(
        self, strikes: Sequence[Listed], side: Side, day: date, moment: int
    ) -> Listed | None:
        """The contract whose price is nearest to the one asked for.

        A call gets cheaper as its strike rises and a put dearer, so halving the
        list finds the place with a handful of downloads.
        """
        wanted = self.option["premium"]
        known: dict[int, float | None] = {}

        def price(place: int) -> float | None:
            if place not in known:
                known[place] = self._price_at(strikes[place], day, moment)
            return known[place]

        low, high = 0, len(strikes) - 1
        while low < high:
            middle = (low + high) // 2
            seen = price(middle)
            # One that has not traded yet is far from the index, where a call or a put is cheap.
            cheap = seen is None or seen <= wanted
            if cheap == (side is Side.BUY):
                high = middle
            else:
                low = middle + 1
        beside = range(max(0, low - _BESIDE), min(len(strikes), low + _BESIDE + 1))
        priced = [(abs(seen - wanted), at) for at in beside if (seen := price(at)) is not None]
        return strikes[min(priced)[1]] if priced else None

    def _pick(self, side: Side, level: float, moment: int) -> Chosen | None:
        """The contract to buy, or None when its prices are not to be had.

        Raises:
            NoContract: When none fits what the setup allows.
        """
        when = datetime.fromtimestamp(moment, IST)
        day = self.job.options[self.option["index"], when.date()]
        strikes = self._strikes(day, "CE" if side is Side.BUY else "PE", when)
        if not strikes:
            raise NoContract("There were no options for that expiry.")
        levels = [each.strike for each in strikes]
        if self.option["strike"] == "distance":
            found: Listed | None = strikes[contracts.at_distance(self.option, side, levels, level)]
        else:
            middle = contracts.nearest(levels, level)
            near = strikes[max(0, middle - contracts.NEAR) : middle + contracts.NEAR + 1]
            found = self._by_price(near, side, when.date(), moment)
        candles = None if found is None else self.job.option_candles(found, when.date())
        price = None if found is None else self._price_at(found, when.date(), moment)
        if found is None or candles is None or price is None:
            return None
        traded = float(candles.volume[candles.time < moment].sum())
        contracts.refuse(
            self.option,
            found.symbol,
            Price(price, volume=traded, open_interest=found.open_interest),
        )
        return Chosen(found.symbol, found.lot, candles)

    def choose(self, side: Side, level: float, moment: int) -> Chosen | str:
        """The contract a signal buys, or the word for why there is none."""
        try:
            return self._pick(side, level, moment) or "no_option_prices"
        except NoContract:
            return "no_option"

    def may_add(self, symbol: str, moment: int) -> bool:
        return contracts.may_buy_now(symbol, self.option, datetime.fromtimestamp(moment, IST))

    def has_prices(self, day: OptionDay, level: float) -> bool:
        """Whether the contracts right for a day can still be priced, judged by the one at the money."""
        opening = datetime(day.day.year, day.day.month, day.day.day, 9, 15, tzinfo=IST)
        try:
            strikes = self._strikes(day, "CE", opening)
        except NoContract:
            # Prices are not what is missing: the setup itself buys nothing that day.
            return True
        if not strikes:
            return False
        middle = strikes[contracts.nearest([each.strike for each in strikes], level)]
        return self.job.raw_option(middle.symbol, day.day) is not None


class OptionJob(Job):
    """One running test of option setups."""

    def __init__(self, test_id: int, user_id: str, request: TestRequest) -> None:
        super().__init__(test_id, user_id, request)
        self.options: dict[tuple[str, date], OptionDay] = {}
        self._index: dict[str, tuple[Candles, list[date]]] = {}
        self._raw: dict[tuple[str, date], Candles | None] = {}
        self._checked_ones: dict[tuple[str, date], Candles | None] = {}
        self._sessions: dict[date, int] = {}
        # No one keeps what buyers and sellers were asking, so that rule is never applied.
        self.cautions = ["spread"]

    # --- Prices ---

    def raw_option(self, symbol: str, day: date) -> Candles | None:
        """A contract's 1-minute candles on a day as the broker gave them, or None."""
        key = (symbol, day)
        if key not in self._raw:
            self.progress(f"Reading {symbol}'s prices"[:80])
            found = past_candles.load((_NFO, symbol, 1), day, day, self.api_key)
            self._raw[key] = found if found is not None and len(found) else None
        return self._raw[key]

    def option_candles(self, listed: Listed, day: date) -> Candles | None:
        """A contract's candles on a day, unless they do not agree with NSE's file."""
        key = (listed.symbol, day)
        if key not in self._checked_ones:
            found = self.raw_option(listed.symbol, day)
            if found is not None:
                self.checks.checked += 1
                problem = check_option(found, listed, self._sessions[day])
                if problem is not None:
                    self.checks.leave_out(key, problem)
                    found = None
            self._checked_ones[key] = found
        return self._checked_ones[key]

    def _index_days(self, index: str, days: Sequence[date]) -> tuple[Candles, list[date]]:
        """An index's candles, and the days on which they agree with NSE's closing value."""
        if index in self._index:
            return self._index[index]
        self.progress(f"Downloading {index}'s past prices")
        candles = past_candles.load(
            (_INDEX_EXCHANGE, index, 1),
            days[0] - timedelta(days=self.warm_up),
            days[-1],
            self.api_key,
        )
        if candles is None:
            raise TestRefused(f"Your broker sent no past prices for {index}. Try again later.")
        good = []
        for day in days:
            listed = self.options.get((index, day))
            if listed is None:
                self._leave_day(day, "no_file")
                continue
            part = past_candles.between(candles, day, day)
            self.checks.checked += 1
            problem = _index_problem(part, listed.index_close)
            if problem is not None:
                self.checks.leave_out((index, day), problem)
                continue
            self._sessions[day] = session_minutes(part.time)
            good.append(day)
        self._index[index] = candles, good
        return self._index[index]

    def _leave_day(self, day: date, why: str) -> None:
        row = {"date": day.isoformat(), "why": why}
        if row not in self.checks.days_left_out:
            self.checks.days_left_out.append(row)

    # --- The steps of a test that differ ---

    def _traded(
        self, symbol: str, trades: Sequence[Mapping[str, Any]], candles: Mapping[str, Candles]
    ) -> Candles | None:
        """A contract's own candles, because its price is not its index's."""
        del candles
        whole: Candles | None = None
        for day in sorted({results.day_of(trade) for trade in trades}):
            found = self.raw_option(symbol, date.fromisoformat(results.date_of(day)))
            if found is not None:
                whole = found if whole is None else past_candles.join(whole, found)
        return whole

    def _stocks_of(
        self, setup: Mapping[str, Any], days: Sequence[date], checks: Checks, by_volume: bool
    ) -> Stocks:
        """The index, watched on the days whose options can still be priced."""
        del checks, by_volume
        index = setup["option"]["index"]
        if index not in option_days.INDEXES:
            raise TestRefused(
                f"{index} options trade on BSE, and past days are checked with NSE's files. "
                "Choose another index for this test."
            )
        if not self.options:
            self.options = option_days.load(
                days, lambda done, total: self.progress("Loading NSE's option files", done, total)
            )
        candles, good = self._index_days(index, days)
        ways = Contracts(self, setup["option"])
        lists = {}
        for day in good:
            level = float(past_candles.between(candles, day, day).open[0])
            if ways.has_prices(self.options[index, day], level):
                lists[day] = [simulate.Watched(index, "both", MARKET_OPEN)]
            else:
                self._leave_day(day, "expired")
        if not lists:
            raise TestRefused(self._nothing_left())
        return {index: candles}, lists

    def _nothing_left(self) -> str:
        whys = {row["why"] for row in self.checks.days_left_out}
        if "expired" in whys:
            return (
                "The options for these days have expired, and your broker no longer gives their "
                "prices. Choose a day since the last expiry, or a strategy that buys a later expiry."
            )
        if "no_file" in whys:
            return (
                "NSE has not published its option file for these days yet. It comes out each "
                "trading evening. Choose an earlier day, or try again tonight."
            )
        return "Your broker's index prices differ from NSE's on these days. Choose other days."

    def _first_wrong(self) -> str:
        """The first option left out, with both figures, so the trader can judge the refusal."""
        for row in self.checks.left_out:
            figure = _FIGURES.get(row["what"])
            if row["symbol"] not in option_days.INDEXES and figure and row["broker"] is not None:
                return (
                    f"First: the {figure} of {row['symbol']} on {row['date']} is "
                    f"{row['broker']:.2f} at your broker and {row['nse']:.2f} at NSE. "
                )
        return ""

    def _walk(self, ready: Ready, shared: simulate.Shared) -> simulate.Walk:
        ways = Contracts(self, ready.setup["option"])
        return OptionWalk(
            ready.setup,
            ready.stocks,
            self.charge_for,
            self.request.worse_pct,
            ways.choose,
            ways.may_add,
            shared,
        )

    def _trade(self, ready: Sequence[Ready], days: Sequence[date]) -> list[simulate.Walk]:
        walks = super()._trade(ready, days)
        for walk in walks:
            unread = walk.missed["no_option_prices"]
            made = len(walk.trades)
            if unread > (unread + made) * MOST_MISSING and (unread > 1 or made == 0):
                raise TestRefused(
                    f"{unread} of {unread + made} signals could not be traded because their "
                    f"options had no right prices, so the result would mislead. {self._first_wrong()}Choose other days, "
                    "or strikes nearer to the index."
                )
        return walks


#: What a figure that differs is called.
_FIGURES = {"high": "highest price", "low": "lowest price", "close": "last price"}


def _index_problem(day: Candles, close: float) -> Problem | None:
    if not len(day):
        return Problem("prices", None, close)
    last = float(day.close[-1])
    if abs(last / close - 1) * 100 > _INDEX_PCT:
        return Problem("close", round(last, 2), close)
    return None


__all__ = ["OptionJob"]
