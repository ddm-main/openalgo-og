"""Runs an option setup over past days: signals come from the index, trades are in its options. No I/O.

It is the stock walk with four answers of its own: which contract a signal buys,
what that contract costs, what it sells for, and how many lots. A trade can be
judged on the option's price or on the index's; it is always bought and sold at
the option's.

When the index is what a trade is judged on, a level is met inside a minute and
the option's price at that instant is not known, so the option's price at the
end of that minute is used.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from services.risk import Side
from services.risk.day_limits import trade_opened
from services.trade_setups import manage
from services.trade_setups.manage import Exit, ExitReason, Levels, NoTrade
from services.trade_setups.rules import Candles
from services.trade_setups.simulate import (
    ChargeFor,
    Open,
    Prepared,
    Shared,
    Signal,
    Walk,
    may_enter_at,
)

#: Closing orders whose price is already the option's own.
_AT_ITS_PRICE = (ExitReason.SQUARE_OFF, ExitReason.DAY_LIMIT)


@dataclass(frozen=True, slots=True)
class Chosen:
    """The contract a signal buys, with its own candles of that day."""

    symbol: str
    lot: int
    candles: Candles


#: Picks a contract for a side at an index price and a moment, or says why there is none.
Choose = Callable[[Side, float, int], Chosen | str]
#: Whether more of a contract may still be bought at a moment.
MayAdd = Callable[[str, int], bool]


@dataclass(slots=True)
class _Bought:
    """The contract of an open trade, and the average price paid for it."""

    chosen: Chosen
    at: Mapping[int, int]
    paid: float


class OptionWalk(Walk):
    """One option setup over a run of days. It has one trade in its index at a time."""

    def __init__(  # noqa: PLR0913 - what is tested, on what, and under which limits
        self,
        setup: Mapping[str, Any],
        stocks: Mapping[str, Prepared],
        charge_for: ChargeFor,
        worse_pct: float,
        choose: Choose,
        may_add: MayAdd,
        shared: Shared | None = None,
    ) -> None:
        super().__init__(setup, stocks, charge_for, worse_pct, shared=shared)
        self.choose = choose
        self.may_add = may_add
        self.on_index = setup["option"]["judge_by"] == "index"
        #: By index, like the open trades.
        self.bought: dict[str, _Bought] = {}

    # --- Prices ---

    def used(self) -> float:
        return sum(
            self.bought[symbol].paid * held.trade.quantity for symbol, held in self.open.items()
        )

    def _is_bought(self, _held: Open) -> bool:
        return True

    def _gain(self, held: Open, price: float) -> float:
        return price - self.bought[held.trade.symbol].paid

    def _last_price(self, symbol: str, moment: int) -> float:
        bought = self.bought[symbol]
        candles = bought.chosen.candles
        place = int(np.searchsorted(candles.time, moment, side="right")) - 1
        return float(candles.close[place])

    def _opening_price(self, symbol: str, moment: int) -> float:
        bought = self.bought[symbol]
        place = bought.at.get(moment)
        if place is None:
            return self._last_price(symbol, moment)
        return float(bought.chosen.candles.open[place])

    def _sold_for(self, held: Open, moment: int, exit_: Exit) -> float:
        price = exit_.price
        if self.on_index and exit_.reason not in _AT_ITS_PRICE:
            price = self._last_price(held.trade.symbol, moment)
        return self._fill(price, buying=False)

    def _judged_close(self, symbol: str, moment: int, index: int) -> float:
        if self.on_index:
            return super()._judged_close(symbol, moment, index)
        return self._last_price(symbol, moment)

    def _pieces(self, symbol: str, candles: Candles, index: int) -> Iterator[tuple[Candles, int]]:
        if self.on_index:
            yield candles, index
            return
        # A minute in which the option did not trade changes nothing for it.
        bought = self.bought[symbol]
        place = bought.at.get(int(candles.time[index]))
        if place is not None:
            yield bought.chosen.candles, place

    # --- Opening, adding and closing ---

    def _enter(self, symbol: str, signal: Signal, index: int, now: float) -> bool:
        """Buy the option a signal asks for at its opening price.

        A limit order starts from the option's price now, so it fills there too.
        """
        candles = self.stocks[symbol].candles
        moment, level = int(candles.time[index]), float(candles.open[index])
        refusal = self._refusal(symbol, signal, level, now)
        chosen = self.choose(signal.side, level, moment) if refusal is None else refusal
        if isinstance(chosen, str):
            self._skip(symbol, moment, signal, chosen)
            return True
        at = {int(time): place for place, time in enumerate(chosen.candles.time)}
        if moment not in at:
            self._skip(symbol, moment, signal, "no_option_prices")
            return True
        price = float(chosen.candles.open[at[moment]])
        if self.setup["entry"]["order"] == "market":
            price = self._fill(price, buying=True)
        side, judged = (signal.side, level) if self.on_index else (Side.BUY, price)
        trade = manage.open_lots(self.setup, symbol, side, judged, now, Levels(), chosen.lot)
        trade = manage.worth_its_charges(self.setup, trade, self.charge_for)
        if isinstance(trade, NoTrade):
            self._skip(symbol, moment, signal, trade.value)
            return True
        if price * trade.quantity > self._free():
            self._skip(symbol, moment, signal, "lots_cost_more")
            return True
        self.state = trade_opened(self.state, symbol)
        self.bought[symbol] = _Bought(chosen, at, price)
        self.open[symbol] = Open(
            trade,
            signal.side,
            moment,
            trade.quantity,
            price,
            trade.stop or judged,
            trade.risk.target_price,
            self._why(symbol, signal),
            charges=self.charge_for("BUY", price * trade.quantity),
        )
        return True

    def _add(self, held: Open, index: int, end: float) -> None:
        trade, symbol = held.trade, held.trade.symbol
        candles, bought = self.stocks[symbol].candles, self.bought[symbol]
        moment = int(candles.time[index])
        if moment not in bought.at:
            return
        level = float(candles.open[index]) if self.on_index else self._opening_price(symbol, moment)
        price = self._fill(self._opening_price(symbol, moment), buying=True)
        # What this price closes comes before buying more, as in a running setup.
        for exit_ in manage.on_price(trade, level, self.setup["exits"]):
            self._closed(held, moment, end, exit_)
        judged = level if self.on_index else price
        if self.state.ended is not None or not manage.may_add(trade, judged, self.setup["exits"]):
            return
        if not self.may_add(bought.chosen.symbol, moment):
            return
        quantity = manage.lots_to_add(self.setup, bought.chosen.lot, price, self._free())
        if quantity < 1:
            if not held.short_of_money:
                held.short_of_money = True
                self._skip(symbol, moment, Signal(held.side, price, 0), "no_money_to_add")
            return
        bought.paid = (bought.paid * trade.quantity + price * quantity) / (
            trade.quantity + quantity
        )
        manage.add(trade, judged, quantity)
        held.more.append((moment, price, quantity))
        held.quantity += quantity
        held.charges += self.charge_for("BUY", price * quantity)

    def _after_exit(self, held: Open, moment: int, reason: ExitReason, end: float) -> None:
        """Turn the other way after an opposite signal, when the setup says so."""
        if reason is not ExitReason.OPPOSITE or not self.setup["option"]["flip"]:
            return
        if not may_enter_at(self.setup["times"], end):
            return
        stock = self.stocks[held.trade.symbol]
        self.waiting[held.trade.symbol] = Signal(
            Side.SELL if held.side is Side.BUY else Side.BUY,
            float(stock.candles.close[stock.at[moment]]),
            end + self.setup["entry"]["cancel_minutes"],
            why="the opposite signal closed the trade before it",
        )

    def _record(self, held: Open, net: float) -> dict[str, Any]:
        symbol = held.trade.symbol
        bought = self.bought.pop(symbol)
        return {
            **super()._record(held, net),
            "symbol": bought.chosen.symbol,
            "side": "buy",
            "entry_price": round(bought.paid, 2),
            "index": symbol,
            "judged_on": symbol if self.on_index else bought.chosen.symbol,
        }

    def _judge_day(self, moment: int, now: float) -> None:
        super()._judge_day(moment, now)
        limit = self.setup["limits"]["open_loss"]
        if not limit["on"] or not self.open:
            return
        prices = {symbol: self._last_price(symbol, moment) for symbol in self.open}
        most = limit["rupees"]
        if limit["by"] == "percent":
            most = self.used() * limit["percent"] / 100
        lost = -sum(
            self._gain(held, prices[symbol]) * held.trade.quantity
            for symbol, held in self.open.items()
        )
        if most <= 0 or lost < most:
            return
        for symbol, held in list(self.open.items()):
            exit_ = manage.close(held.trade, prices[symbol], ExitReason.DAY_LIMIT)
            self._closed(held, moment, now, exit_)


__all__ = ["Choose", "Chosen", "MayAdd", "OptionWalk"]
