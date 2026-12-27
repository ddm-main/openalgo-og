"""Counts how a test's prices compare with NSE's files, and refuses one that rests on wrong ones."""

from __future__ import annotations

from collections.abc import Set as AbstractSet
from datetime import date
from typing import Any

from database import stock_filter_db
from services.trade_setups import price_scale
from services.trade_setups.data_check import NseDay, Problem, check_day, volume_off
from services.trade_setups.rules import Candles

#: Stocks and days left out that a result names one by one.
_MOST_NAMED = 100


class TestRefused(Exception):
    """The test cannot be done; the message is written for the trader."""


class Checks:
    """How many stock-days were compared with NSE's file, and those left out."""

    def __init__(self) -> None:
        self.checked = self.unchecked = self.volume_off = 0
        self.left_out: list[dict[str, Any]] = []
        #: Whole days left out of an option test, and why.
        self.days_left_out: list[dict[str, str]] = []
        #: Stocks the broker had no past prices for.
        self.no_prices: list[str] = []
        #: Stock days shown on another scale by the broker since a split or a bonus.
        self.rescaled = 0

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

    def judge(self, most: float) -> None:
        """Refuse a result when more than ``most`` of what was checked had wrong prices."""
        if len(self.left_out) > self.checked * most:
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
            "no_prices": self.no_prices[:_MOST_NAMED],
            "no_prices_count": len(self.no_prices),
            "rescaled": self.rescaled,
        }


def nse_day(day: date) -> dict[str, NseDay]:
    """Every share NSE's file has for a day, empty when that file is not loaded."""
    ranges = stock_filter_db.ranges_on(day)
    return {
        row.symbol: NseDay(*ranges[row.symbol], row.close, row.volume, row.traded_value)
        for row in stock_filter_db.shares_on(day)
        if row.symbol in ranges
    }


class Truth:
    """NSE's own figures for the days of a test, on the scale the broker shows each stock's prices in."""

    def __init__(self, today: date) -> None:
        self.today = today
        self._days: dict[date, dict[str, NseDay]] = {}
        self._changed: dict[date, AbstractSet[str]] = {}

    def of(self, symbol: str, day: date, candles: Candles) -> tuple[NseDay | None, float]:
        """NSE's figures for a stock's day, and how many times that day's price its candles show.

        ``candles`` are the broker's for that day only.
        """
        if day not in self._days:
            self._days[day] = nse_day(day)
            self._changed[day] = stock_filter_db.price_changes_between(day, self.today)
        found = self._days[day].get(symbol)
        if found is None or symbol not in self._changed[day]:
            return found, 1.0
        scale = price_scale.scale_of(candles, found)
        return price_scale.rescaled(found, scale), scale
