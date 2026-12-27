"""Runs a setup over past days, candle by candle, as it would have traded. No I/O.

Three choices keep a result from looking better than trading would have been:

* A signal is known when its candle closes, and the trade opens at the next
  candle's opening price.
* Inside a candle the order of its high and low is unknown, so the price is
  taken to go against the trade first. Intraday trades are judged on 1-minute
  candles and swing trades on 5-minute ones, which leaves little to guess.
* Every buy costs a little more and every sale brings a little less than the
  candle says, by ``worse_pct``.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from typing import Any

import numpy as np

from services.risk import Side
from services.risk.day_limits import (
    DayEnd,
    DayLimits,
    DayState,
    judge_money,
    trade_closed,
    trade_opened,
    why_not_open,
)
from services.trade_setups import keeping, manage, reasons, rules
from services.trade_setups.manage import Exit, ExitReason, Levels, NoTrade, Trade
from services.trade_setups.rules import Candles, Flags, Floats
from services.trade_setups.settings import CANDLE_MINUTES, minutes_of

#: Charges in rupees for one fill: BUY or SELL, and its value in rupees.
ChargeFor = Callable[[str, float], float]
#: A stock's smaller candles for one day, or None when there are none.
Inside = Callable[[str, int], Candles | None]

#: A running setup reads candles this often, or every minute when it trades on smaller ones.
READ_MINUTES = 5
#: How far a day's small candles may be from its daily one, as a share of the price.
_MOST_APART = 0.01
MARKET_CLOSE = 15 * 60 + 30


@dataclass(frozen=True, slots=True)
class Watched:
    """A stock on a day's list, the side it is listed for, and when it joined."""

    symbol: str
    side: str
    from_minute: int


@dataclass(frozen=True, slots=True)
class Prepared:
    """A stock's candles with every signal and level the walk needs, one value per candle."""

    candles: Candles
    buy: Flags
    sell: Flags
    against_buy: Flags
    against_sell: Flags
    #: Where the entry rules still agree with an open buy, and with an open sell.
    still_buy: Flags
    still_sell: Flags
    atr: Floats
    range_high: Floats
    range_low: Floats
    line: Floats
    last_close: Floats
    #: How many times its usual volume the signal candle traded.
    busy: Floats
    #: Where a running setup would have read the candles.
    read: Flags
    at: Mapping[int, int]
    #: Why each signal came, by its candle.
    why: Mapping[int, str] = field(default_factory=dict)


@dataclass(slots=True)
class Open:
    """A trade as it goes, with what it has made and cost so far."""

    trade: Trade
    side: Side
    entry_time: int
    quantity: int
    first_price: float
    first_stop: float
    target: float | None
    why: str
    exits: list[tuple[int, Exit]] = field(default_factory=list)
    charges: float = 0.0
    gross: float = 0.0
    #: Why a swing trade closes at the next opening price.
    leaving: ExitReason | None = None
    #: Whether more is to be bought at the next opening price, if the gain is still there.
    adding: bool = False
    #: Each time more was bought: when, at what price and how many.
    more: list[tuple[int, float, int]] = field(default_factory=list)
    #: Whether it was noted that no money was left to buy more.
    short_of_money: bool = False
    #: Whether it is an intraday trade bought again for delivery.
    kept: bool = False
    #: Whether it was already decided if this trade is kept.
    judged: bool = False
    #: The latest price of a kept trade.
    last: float = 0.0


@dataclass(frozen=True, slots=True)
class Signal:
    """A signal waiting to become a trade, and until when an order for it would stand."""

    side: Side
    price: float
    until: float
    #: The candle it came from, or -1 when it did not come from one here.
    index: int = -1
    #: Why it came, when no candle says so.
    why: str = ""


def trades_on(times: Mapping[str, Any], weekday: int) -> bool:
    """Whether a setup trades on a weekday, Monday being 0. A weekend session counts as chosen."""
    names = ("mon", "tue", "wed", "thu", "fri")
    return weekday >= len(names) or bool(times.get(names[weekday], True))


def may_enter_at(times: Mapping[str, Any], minute: float) -> bool:
    """Whether new trades are allowed at a minute of the day."""
    if not minutes_of(times["first_entry"]) <= minute <= minutes_of(times["last_entry"]):
        return False
    return not (
        times["pause"] and minutes_of(times["pause_from"]) <= minute < minutes_of(times["pause_to"])
    )


def ran_past(entry: Mapping[str, Any], signal: Signal, price: float) -> bool:
    """Whether a price is already too far beyond the signal to follow at market."""
    if entry["order"] != "market" or not entry["most_late_pct"]:
        return False
    # Rounded, so a price exactly at the limit is not turned away by a rounding error.
    beyond = round((price / signal.price - 1) * 100, 6)
    return (beyond if signal.side is Side.BUY else -beyond) > entry["most_late_pct"]


def limit_price(entry: Mapping[str, Any], signal: Signal) -> float:
    """The worst price a limit order for a signal accepts."""
    share = entry["limit_pct"] / 100
    return signal.price * (1 + share if signal.side is Side.BUY else 1 - share)


def first_strength(entry: Mapping[str, Any], stock: Prepared, index: int) -> float:
    """How strongly a signal asks to be taken before others that came with it. Zero is unranked."""
    first = entry.get("first", "list")
    if first == "volume":
        value = float(stock.busy[index])
    elif first == "move":
        value = abs(float(stock.candles.close[index] / stock.last_close[index]) - 1)
    else:
        return 0.0
    return 0.0 if np.isnan(value) else value


def refused_by_day(
    entry: Mapping[str, Any], side: Side, price: float, last_close: float, nifty: bool | None
) -> str | None:
    """Why the day so far keeps a setup out of a signal, or None. An unknown value refuses."""
    if entry["most_run_pct"]:
        move = round(abs(price / last_close - 1) * 100, 6)
        if not move <= entry["most_run_pct"]:
            return "moved_too_far"
    if entry.get("with_nifty") and (nifty is None or nifty != (side is Side.BUY)):
        return "against_nifty"
    return None


def _expand(values: Any, finished: Any) -> Any:
    """A larger candle's values at each small candle, blank before the first is finished."""
    spread = np.asarray(values)[finished]
    if spread.dtype == np.bool_:
        return spread & (finished >= 0)
    return np.where(finished >= 0, spread, np.nan)


def _trail_line(trail: Mapping[str, Any], candles: Candles) -> Floats:
    if trail["on"] and trail["type"] == "supertrend":
        return rules.supertrend(candles, trail["length"], trail["factor"])[0]
    if trail["on"] and trail["type"] == "average":
        return rules.average(trail["average"], candles.close, trail["length"])
    return np.full(len(candles), np.nan)


def prepare(setup: Mapping[str, Any], base: Candles) -> Prepared:
    """Work out every signal of a setup on one stock.

    ``base`` may hold smaller candles than the setup trades on: signals then
    come from the larger ones, and exits are still judged on the small ones.
    """
    size = CANDLE_MINUTES[setup["entry"]["candle"]]
    if size == base.minutes:
        candles, finished = base, np.arange(len(base))
    else:
        candles, finished = rules.larger(base, size)
    just_closed = np.diff(finished, prepend=-1) > 0
    exits = setup["exits"]
    says = rules.entries(setup["entry"], candles)
    against = rules.judge(exits["opposite"], candles)
    stop = exits["stop"]
    atr = (
        rules.atr(candles, stop["atr_length"])
        if stop["type"] == "atr"
        else np.full(len(candles), np.nan)
    )
    trigger = setup["entry"]["trigger"]
    if trigger["rule"] == "opening_range":
        high, low = rules.opening_range(candles, trigger["values"]["minutes"])
    else:
        high = low = np.full(len(candles), np.nan)
    return Prepared(
        candles=base,
        buy=_expand(says.buy, finished) & just_closed,
        sell=_expand(says.sell, finished) & just_closed,
        against_buy=_expand(against.turns_down, finished) & just_closed,
        against_sell=_expand(against.turns_up, finished) & just_closed,
        still_buy=_expand(says.still_buy, finished) & just_closed,
        still_sell=_expand(says.still_sell, finished) & just_closed,
        atr=_expand(atr, finished),
        range_high=_expand(high, finished),
        range_low=_expand(low, finished),
        line=_expand(_trail_line(exits["trail"], candles), finished),
        last_close=rules.previous_day(base)[2],
        busy=_expand(reasons.usual_volume_times(candles), finished),
        read=(base.minute + base.minutes - rules.MARKET_OPEN) % min(READ_MINUTES, size) == 0,
        at=_places(base),
    )


def _places(candles: Candles) -> dict[int, int]:
    return {int(moment): index for index, moment in enumerate(candles.time)}


def for_days(setup: Mapping[str, Any], base: Candles, days: Collection[int] | None) -> Prepared:
    """A stock prepared for a walk: only the days it is watched, with each signal's reason.

    The days before them settle the indicators and are then let go, so that a
    long test of many stocks fits in memory. ``None`` keeps every day.
    """
    whole = prepare(setup, base)
    kept = np.arange(len(base)) if days is None else np.flatnonzero(np.isin(base.day, list(days)))
    signals = [
        (int(index), Side.BUY if whole.buy[index] else Side.SELL)
        for index in kept[whole.buy[kept] | whole.sell[kept]]
    ]
    words = reasons.reasons_for(setup["entry"], base, signals)
    candles = Candles(
        minutes=base.minutes,
        **{
            part.name: getattr(base, part.name)[kept]
            for part in fields(base)
            if part.name != "minutes"
        },
    )
    arrays = {
        part.name: getattr(whole, part.name)[kept]
        for part in fields(whole)
        if part.name not in ("candles", "at", "why")
    }
    place = {int(index): new for new, index in enumerate(kept)}
    return Prepared(
        candles=candles,
        at=_places(candles),
        why={place[index]: text for index, text in words.items()},
        **arrays,
    )


def _known(value: float) -> float | None:
    return None if np.isnan(value) else float(value)


def _prices_in(trade: Trade, candles: Candles, index: int) -> Iterator[float]:
    """The prices a trade meets inside a candle: open, against it, for it, close.

    A level that is crossed is met at the level itself, which is where it would
    have filled. Read lazily, because each price can move the stop.
    """
    first, last = float(candles.open[index]), float(candles.close[index])
    high, low = float(candles.high[index]), float(candles.low[index])
    worst, best = (low, high) if trade.is_long else (high, low)

    def against(price: float) -> float:
        stop = trade.stop
        if stop is None or trade.gain_at(price) > trade.gain_at(stop):
            return price
        return stop

    yield first
    yield against(worst)
    levels = [price for price, _shares in trade.parts]
    if trade.risk.target_price is not None:
        levels.append(trade.risk.target_price)
    for level in sorted(levels, key=trade.gain_at):
        if trade.gain_at(first) < trade.gain_at(level) <= trade.gain_at(best):
            yield level
    yield best
    yield against(last)


def _same_day(finer: Candles, daily: Candles, index: int) -> bool:
    """Whether small candles show the prices of a daily one.

    After a split a broker may adjust one and not the other, and an exit judged
    on the wrong one would show a profit that never was.
    """
    if not len(finer):
        return False
    pairs = (
        (float(finer.high.max()), float(daily.high[index])),
        (float(finer.low.min()), float(daily.low[index])),
    )
    return all(abs(small / whole - 1) <= _MOST_APART for small, whole in pairs)


@dataclass(frozen=True, slots=True)
class Delivery:
    """What keeping trades for swing needs. Read only for the stocks of trades worth keeping."""

    charge_for: ChargeFor
    #: Whether a stock's daily Supertrend was up before a day began, or None when not known.
    up: Callable[[str, int], bool | None]
    #: A stock's candles on a later day, or None when they are missing or wrong.
    candles: Callable[[str, int], Candles | None]


@dataclass(slots=True)
class Shared:
    """What setups trading together share: money, open trades, and a day's loss limit."""

    money: float
    most_open: int
    #: The most they may lose together in a day, or None.
    loss: float | None
    walks: list[Walk] = field(default_factory=list)

    def is_full(self) -> bool:
        return sum(len(walk.open) + len(walk.kept) for walk in self.walks) >= self.most_open

    def free(self) -> float:
        return self.money - sum(walk.used() for walk in self.walks)

    def judge(self) -> None:
        """End every setup's day once together they have lost the most allowed."""
        made = sum(walk.state.realized + walk.unrealized + walk.kept_made for walk in self.walks)
        if self.loss is None or made > -self.loss:
            return
        for walk in self.walks:
            walk.state = replace(walk.state, ended=walk.state.ended or DayEnd.TOTAL)


class Walk:
    """One setup over a run of days."""

    def __init__(  # noqa: PLR0913 - what is tested, on what, and under which limits
        self,
        setup: Mapping[str, Any],
        stocks: Mapping[str, Prepared],
        charge_for: ChargeFor,
        worse_pct: float,
        nifty_up: Mapping[int, bool] | None = None,
        shared: Shared | None = None,
        inside: Inside | None = None,
        delivery: Delivery | None = None,
    ) -> None:
        self.setup = setup
        self.delivery = delivery
        self.kept_setup = {} if delivery is None else keeping.kept_setup(setup)
        #: Trades kept for swing. They have limits of their own, not the setup's daily ones.
        self.kept: dict[str, Open] = {}
        #: Today's candles of each, with the place of each moment in them.
        self.kept_today: dict[str, tuple[Candles, Mapping[int, int]]] = {}
        #: What they made today: closed ones in full, and open ones at the last prices.
        self.kept_made = self._kept_closed = 0.0
        self.stocks = stocks
        self.charge_for = charge_for
        self.worse = worse_pct / 100
        self.nifty_up = nifty_up or {}
        self.limits: DayLimits = manage.day_limits(setup["limits"], setup["quantity"]["capital"])
        self.trades: list[dict[str, Any]] = []
        self.missed: Counter[str] = Counter()
        #: Each signal not traded, with when and why.
        self.skipped: list[dict[str, Any]] = []
        self.shared = shared
        if shared is not None:
            shared.walks.append(self)
        self.inside = inside
        #: Days a swing trade was judged on its daily candle, for want of smaller ones.
        self.rough = 0
        #: What the open trades would make at the last prices, after charges so far.
        self.unrealized = 0.0
        self.ended: dict[int, str] = {}
        #: When each of those days ended.
        self.ended_at: dict[int, int] = {}
        self.state = DayState()
        self.open: dict[str, Open] = {}
        self.waiting: dict[str, Signal] = {}
        #: Stocks this candle closed a trade in. A running setup hears a candle once: for the
        #: trade it holds, or for a new one, never both.
        self.heard: set[str] = set()
        self.week: defaultdict[int, float] = defaultdict(float)

    # --- What an option trade answers in its own way ---

    def _is_bought(self, held: Open) -> bool:
        return held.trade.is_long

    def _gain(self, held: Open, price: float) -> float:
        """What one share has made at a price."""
        return held.trade.gain_at(price)

    def _sold_for(self, held: Open, _moment: int, exit_: Exit) -> float:
        """What a closing order fills at."""
        return self._fill(exit_.price, buying=not held.trade.is_long)

    def _judged_close(self, symbol: str, _moment: int, index: int) -> float:
        """The price a trade's candle rules are judged at."""
        return float(self.stocks[symbol].candles.close[index])

    def _opening_price(self, symbol: str, moment: int) -> float:
        """The price a trade closes at when it is closed at the start of a candle."""
        stock = self.stocks[symbol]
        index = stock.at.get(moment)
        if index is None:
            return self._last_price(symbol, moment)
        return float(stock.candles.open[index])

    def _after_exit(self, held: Open, moment: int, reason: ExitReason, end: float) -> None:
        """What follows a trade closed by its candle rules."""

    def used(self) -> float:
        """The money in this setup's open trades."""
        return sum(
            held.trade.risk.entry_price * held.trade.quantity
            for held in (*self.open.values(), *self.kept.values())
        )

    def _skip(self, symbol: str, moment: int, signal: Signal, reason: str) -> None:
        self.missed[reason] += 1
        self.skipped.append(
            {
                "time": moment,
                "symbol": symbol,
                "side": signal.side.value.lower(),
                "price": round(signal.price, 2),
                "reason": reason,
                "why": self._why(symbol, signal),
            }
        )

    def _why(self, symbol: str, signal: Signal) -> str:
        return signal.why or self.stocks[symbol].why.get(signal.index, "")

    # --- Fills ---

    def _fill(self, price: float, buying: bool) -> float:
        return price * (1 + self.worse if buying else 1 - self.worse)

    def _closed(self, held: Open, moment: int, now: float, exit_: Exit) -> None:
        price = self._sold_for(held, moment, exit_)
        held.exits.append((moment, Exit(exit_.quantity, price, exit_.reason)))
        charge_for = self.charge_for
        if held.kept and self.delivery is not None:
            charge_for = self.delivery.charge_for
        held.charges += charge_for(
            "SELL" if self._is_bought(held) else "BUY", price * exit_.quantity
        )
        held.gross += self._gain(held, price) * exit_.quantity
        if held.trade.quantity > 0:
            return
        net = held.gross - held.charges
        self.week[self._week_of(moment)] += net
        self.trades.append(self._record(held, net))
        if held.kept:
            self._kept_closed += net
            del self.kept[held.trade.symbol]
            return
        by_stop = exit_.reason in manage.STOP_EXITS
        self.state = trade_closed(self.state, self.limits, held.trade.symbol, net, by_stop, now)
        del self.open[held.trade.symbol]

    @staticmethod
    def _week_of(moment: int) -> int:
        """A number each Monday-to-Sunday week has of its own; day 0 was a Thursday."""
        return ((moment + 19_800) // 86_400 + 3) // 7

    def _record(self, held: Open, net: float) -> dict[str, Any]:
        entry = held.trade.risk.entry_price
        return {
            "symbol": held.trade.symbol,
            "side": "buy" if held.trade.is_long else "sell",
            "entry_time": held.entry_time,
            # The average of every buy.
            "entry_price": round(entry, 2),
            "first_price": round(held.first_price, 2),
            "more": [
                {"time": moment, "price": round(price, 2), "quantity": quantity}
                for moment, price, quantity in held.more
            ],
            "why": held.why,
            "quantity": held.quantity,
            "stop": round(held.first_stop, 2),
            "target": None if held.target is None else round(held.target, 2),
            "exits": [
                {
                    "time": moment,
                    "price": round(exit_.price, 2),
                    "quantity": exit_.quantity,
                    "reason": exit_.reason.value,
                }
                for moment, exit_ in held.exits
            ],
            "gross": round(held.gross, 2),
            "charges": round(held.charges, 2),
            "net": round(net, 2),
            **({"kept": True} if held.kept else {}),
        }

    def _order_price(self, signal: Signal, candles: Candles, index: int) -> float | None:
        """What an order for a signal fills at inside a candle, or None when it does not."""
        entry, buying = self.setup["entry"], signal.side is Side.BUY
        first = float(candles.open[index])
        if entry["order"] == "market":
            return self._fill(first, buying)
        limit = limit_price(entry, signal)
        if first <= limit if buying else first >= limit:
            return first
        reached = candles.low[index] <= limit if buying else candles.high[index] >= limit
        return limit if reached else None

    def _refusal(self, symbol: str, signal: Signal, price: float, now: float) -> str | None:
        """Why no trade may be opened for a signal now, whatever it would cost."""
        refusal = why_not_open(self.state, self.limits, symbol, now)
        if refusal is not None:
            return refusal.value
        if self.shared is not None and self.shared.is_full():
            return "section_open"
        return "ran_away" if ran_past(self.setup["entry"], signal, price) else None

    def _enter(self, symbol: str, signal: Signal, index: int, now: float) -> bool:
        """Try to open a trade. False while its order would still be waiting to fill."""
        stock, side = self.stocks[symbol], signal.side
        moment = int(stock.candles.time[index])
        refusal = self._refusal(symbol, signal, float(stock.candles.open[index]), now)
        if refusal is not None:
            self._skip(symbol, moment, signal, refusal)
            return True
        price = self._order_price(signal, stock.candles, index)
        if price is None:
            if now + stock.candles.minutes < signal.until:
                return False
            self._skip(symbol, moment, signal, "not_filled")
            return True
        before = index - 1
        trade = manage.open_trade(
            self.setup,
            symbol,
            side,
            price,
            now,
            Levels(
                _known(stock.atr[before]),
                _known(stock.range_high[before]),
                _known(stock.range_low[before]),
            ),
            self._free(),
        )
        if isinstance(trade, NoTrade):
            self._skip(symbol, moment, signal, trade.value)
            return True
        self.state = trade_opened(self.state, symbol)
        self.open[symbol] = Open(
            trade,
            side,
            moment,
            trade.quantity,
            price,
            trade.stop or price,
            trade.risk.target_price,
            self._why(symbol, signal),
            charges=self.charge_for(side.value.upper(), price * trade.quantity),
        )
        return True

    def _free(self) -> float:
        """The money a buy may use: this setup's own, within what the section has left."""
        own = float(self.setup["quantity"]["capital"]) - self.used()
        return own if self.shared is None else min(own, self.shared.free())

    def _add(self, held: Open, index: int, end: float) -> None:
        """Buy more of a winning trade at a candle's opening price, if it is still winning there."""
        trade, candles = held.trade, self.stocks[held.trade.symbol].candles
        first, moment = float(candles.open[index]), int(candles.time[index])
        # What this price closes comes before buying more, as in a running setup.
        for exit_ in manage.on_price(trade, first, self.setup["exits"]):
            self._closed(held, moment, end, exit_)
        price = self._fill(first, buying=trade.is_long)
        if self.state.ended is not None or not manage.may_add(trade, price, self.setup["exits"]):
            return
        quantity = manage.shares_to_add(self.setup, trade, price, self._free())
        if quantity < 1:
            if not held.short_of_money:
                held.short_of_money = True
                self._skip(trade.symbol, moment, Signal(held.side, price, 0), "no_money_to_add")
            return
        manage.add(trade, price, quantity)
        held.more.append((moment, price, quantity))
        held.quantity += quantity
        held.charges += self.charge_for(held.side.value, price * quantity)

    # --- Keeping a trade for swing ---

    def _decide(self, held: Open, index: int, end: float) -> None:
        """Close a trade near the end of the day and buy it again for delivery, if it earned that."""
        held.judged = True
        symbol, trade, candles = (
            held.trade.symbol,
            held.trade,
            self.stocks[held.trade.symbol].candles,
        )
        first, moment = float(candles.open[index]), int(candles.time[index])
        for exit_ in manage.on_price(trade, first, self.setup["exits"]):
            self._closed(held, moment, end, exit_)
        if self.delivery is None or trade.quantity == 0 or self.state.ended is not None:
            return
        if len(self.kept) >= self.setup["exits"]["keep"]["most"]:
            return
        day = int(candles.day[index])
        if not keeping.has_earned(trade, held.gross, first) or not self.delivery.up(symbol, day):
            return
        quantity = trade.quantity
        self._closed(held, moment, end, manage.close(trade, first, ExitReason.KEPT))
        price = self._fill(first, buying=True)
        quantity = keeping.quantity_kept(quantity, price, self._free())
        kept = manage.open_kept(self.kept_setup, symbol, price, day, quantity)
        if isinstance(kept, NoTrade):
            return
        self.kept[symbol] = Open(
            kept,
            Side.BUY,
            moment,
            quantity,
            price,
            kept.stop or price,
            kept.risk.target_price,
            keeping.WHY,
            charges=self.delivery.charge_for("BUY", price * quantity),
            kept=True,
            last=price,
        )
        self.kept_today[symbol] = (candles, self.stocks[symbol].at)

    def _manage_kept(self, held: Open, index: int, start: float, end: float) -> None:
        """Judge a kept trade over one candle: this morning's rules, then its price."""
        candles = self.kept_today[held.trade.symbol][0]
        moment = int(candles.time[index])
        held.last = float(candles.close[index])
        if held.leaving is not None and start >= keeping.MORNING:
            first = float(candles.open[index])
            self._closed(held, moment, end, manage.close(held.trade, first, held.leaving))
            return
        for price in _prices_in(held.trade, candles, index):
            for exit_ in manage.on_price(held.trade, price, self.kept_setup["exits"]):
                self._closed(held, moment, end, exit_)
            if held.trade.quantity == 0:
                return

    def _follow_kept(self, moment: int, start: float, end: float) -> None:
        for symbol, held in list(self.kept.items()):
            index = self.kept_today[symbol][1].get(moment) if symbol in self.kept_today else None
            if index is not None:
                self._manage_kept(held, index, start, end)
        self.kept_made = self._kept_closed + sum(
            held.trade.gain_at(held.last) * held.trade.quantity - held.charges
            for held in self.kept.values()
        )

    def _start_kept(self, day: int) -> None:
        """Today's candles of each kept trade, and what the finished daily ones say about it."""
        self.kept_made = self._kept_closed = 0.0
        self.kept_today.clear()
        if self.delivery is None:
            return
        for symbol, held in self.kept.items():
            candles = self.delivery.candles(symbol, day)
            if candles is not None:
                self.kept_today[symbol] = (candles, _places(candles))
            up = self.delivery.up(symbol, day)
            held.leaving = keeping.morning_exit(self.kept_setup, day - held.trade.opened_at, up)

    # --- One moment ---

    def _manage(self, held: Open, index: int, end: float) -> None:
        stock = self.stocks[held.trade.symbol]
        candles, exits = stock.candles, self.setup["exits"]
        moment = int(candles.time[index])
        if held.leaving is not None:
            first = float(candles.open[index])
            self._closed(held, moment, end, manage.close(held.trade, first, held.leaving))
            return
        for finer, place in self._pieces(held.trade.symbol, candles, index):
            for price in _prices_in(held.trade, finer, place):
                for exit_ in manage.on_price(held.trade, price, exits):
                    self._closed(held, int(finer.time[place]), end, exit_)
                if held.trade.quantity == 0:
                    return
        if not stock.read[index]:
            return
        last = self._judged_close(held.trade.symbol, moment, index)
        against = stock.against_buy if held.trade.is_long else stock.against_sell
        reason = manage.on_candle(held.trade, last, end, bool(against[index]), exits)
        if reason is not None and "square_off" not in self.setup["times"]:
            # A daily candle is known only after the market has closed.
            held.leaving = reason
            return
        if reason is not None:
            self.heard.add(held.trade.symbol)
            self._closed(held, moment, end, manage.close(held.trade, last, reason))
            self._after_exit(held, moment, reason, end)
            return
        manage.follow_line(held.trade, last, _known(stock.line[index]))
        agrees = stock.still_buy if held.trade.is_long else stock.still_sell
        times = self.setup["times"]
        held.adding = bool(agrees[index]) and (
            "square_off" not in times or may_enter_at(times, end)
        )

    def _pieces(self, symbol: str, candles: Candles, index: int) -> Iterator[tuple[Candles, int]]:
        """A candle as the smaller ones inside it, where there are any."""
        if self.inside is not None:
            finer = self.inside(symbol, int(candles.day[index]))
            if finer is not None and _same_day(finer, candles, index):
                yield from ((finer, place) for place in range(len(finer)))
                return
            self.rough += 1
        yield candles, index

    def _last_price(self, symbol: str, moment: int) -> float:
        """The latest close by a moment: a stock that did not trade keeps its last price."""
        candles = self.stocks[symbol].candles
        return float(candles.close[int(np.searchsorted(candles.time, moment, side="right")) - 1])

    def _judge_day(self, moment: int, now: float) -> None:
        """The day's money at the candles' closes, and closing everything when the setup says so."""
        was_over = self.state.ended is not None
        prices = {symbol: self._last_price(symbol, moment) for symbol in self.open}
        unrealized = sum(
            self.open[symbol].gross
            - self.open[symbol].charges
            + self._gain(self.open[symbol], price) * self.open[symbol].trade.quantity
            for symbol, price in prices.items()
        )
        self.unrealized = unrealized
        self.state = judge_money(self.state, self.limits, unrealized)
        if self.shared is not None:
            self.shared.judge()
        if self.state.ended is None:
            return
        self.ended_at.setdefault((moment + 19_800) // 86_400, moment)
        if not was_over:
            self.waiting.clear()
        locked = self.state.ended.value == "lock"
        if locked or self.setup["limits"]["at_limit"] == "close":
            for symbol, price in prices.items():
                held = self.open[symbol]
                self._closed(
                    held, moment, now, manage.close(held.trade, price, ExitReason.DAY_LIMIT)
                )

    def _wanted(self, watched: Watched, index: int, end: float) -> Signal | None:
        """What a stock signals at a candle's close, if the setup would take it."""
        stock, entry = self.stocks[watched.symbol], self.setup["entry"]
        side = Side.BUY if stock.buy[index] else Side.SELL if stock.sell[index] else None
        if side is None:
            return None
        if watched.side not in ("both", side.value.lower()):
            return None
        price = float(stock.candles.close[index])
        nifty = self.nifty_up.get(int(stock.candles.time[index]))
        refusal = refused_by_day(entry, side, price, float(stock.last_close[index]), nifty)
        signal = Signal(side, price, end + entry["cancel_minutes"], index)
        if refusal is not None:
            self._skip(watched.symbol, int(stock.candles.time[index]), signal, refusal)
            return None
        return signal

    def _square_off(self, moment: int, now: float) -> None:
        for symbol, held in list(self.open.items()):
            price = self._opening_price(symbol, moment)
            self._closed(held, moment, now, manage.close(held.trade, price, ExitReason.SQUARE_OFF))
        self.unrealized = 0.0

    # --- A day ---

    def day(self, day: int, watched: Sequence[Watched]) -> None:
        """Trade one day's list. An intraday setup has nothing open at its end."""
        for _moment in self.moments(day, watched):
            pass

    def moments(self, day: int, watched: Sequence[Watched]) -> Iterator[int]:
        """Trade one day a candle at a time, so setups that share money can go side by side.

        Only the stocks a running setup would watch are, which are the first on the list.
        """
        midnight = day * 86_400 - 19_800
        week = self.week[self._week_of(midnight + 1)]
        # Set before the first candle, because setups that share a limit read each other's day.
        self.state = DayState(open_trades=len(self.open), week_before=week)
        self.unrealized = 0.0
        self._start_kept(day)
        most = self.setup["entry"].get("most_stocks", len(watched))
        return self._moments(day, midnight, watched[:most])

    def _moments(self, day: int, midnight: int, watched: Sequence[Watched]) -> Iterator[int]:
        if "square_off" in self.setup["times"]:
            if trades_on(self.setup["times"], (day + 3) % 7):
                yield from self._intraday(midnight, watched)
            elif self.kept:
                yield from self._only_kept(midnight, rules.MARKET_OPEN)
        else:
            self._one_candle(midnight + rules.MARKET_OPEN * 60, day, watched)
        if self.state.ended is not None:
            self.ended[day] = self.state.ended.value

    def _step(self, moment: int, start: float, end: float) -> None:
        """Waiting orders, then open trades, then the day's money, over one candle."""
        self.heard.clear()
        # A trade that is winning gets the money before a new one does.
        for symbol, held in list(self.open.items()):
            index = self.stocks[symbol].at.get(moment)
            if held.adding and index is not None:
                self._add(held, index, end)
            held.adding = False
        for symbol, signal in list(self.waiting.items()):
            index = self.stocks[symbol].at.get(moment)
            if index is None or self._enter(symbol, signal, index, start):
                del self.waiting[symbol]
        for symbol, held in list(self.open.items()):
            index = self.stocks[symbol].at.get(moment)
            if index is None:
                continue
            if not held.judged and "keep" in self.setup["exits"] and keeping.due(self.setup, start):
                self._decide(held, index, end)
            if held.trade.quantity > 0:
                self._manage(held, index, end)
        self._follow_kept(moment, start, end)
        self._judge_day(moment, end)

    def _look(self, moment: int, end: float, watched: Sequence[Watched]) -> None:
        found: list[tuple[float, str, Signal]] = []
        for stock in watched:
            index = self.stocks[stock.symbol].at.get(moment)
            taken = (self.open, self.waiting, self.heard, self.kept)
            if index is None or any(stock.symbol in symbols for symbols in taken):
                continue
            wanted = self._wanted(stock, index, end)
            if wanted is not None:
                strength = first_strength(self.setup["entry"], self.stocks[stock.symbol], index)
                found.append((strength, stock.symbol, wanted))
        # Sorting keeps the list's own order between equals.
        for _strength, symbol, wanted in sorted(found, key=lambda item: -item[0]):
            self.waiting[symbol] = wanted

    def _intraday(self, midnight: int, watched: Sequence[Watched]) -> Iterator[int]:
        times = self.setup["times"]
        self.waiting.clear()
        size = next((stock.candles.minutes for stock in self.stocks.values()), 5)
        square_off = minutes_of(times["square_off"])
        minute = rules.MARKET_OPEN
        while minute < square_off:
            moment, end = midnight + minute * 60, minute + size
            self._step(moment, minute, end)
            if may_enter_at(times, end):
                self._look(moment, end, [stock for stock in watched if stock.from_minute <= end])
            yield minute
            minute = end
        self._square_off(midnight + minute * 60, minute)
        if self.state.ended is not None:
            # The trades closed just now can be what reached a limit.
            self.ended_at.setdefault((midnight + 19_800) // 86_400, midnight + minute * 60)
        yield from self._only_kept(midnight, minute)

    def _only_kept(self, midnight: int, minute: int) -> Iterator[int]:
        """The part of a day in which only kept trades are watched, to the market's close."""
        size = next((stock.candles.minutes for stock in self.stocks.values()), 5)
        while self.kept and minute < MARKET_CLOSE:
            self._follow_kept(midnight + minute * 60, minute, minute + size)
            if self.shared is not None:
                self.shared.judge()
            yield minute
            minute += size

    def _one_candle(self, moment: int, day: int, watched: Sequence[Watched]) -> None:
        """A swing setup's day: one candle, orders from the day before, and nothing closed at its end.

        Time is counted in days here, as a swing setup's time limit is.
        """
        self._step(moment, day, day)
        self._look(moment, day, watched)

    def finish(self, day: int) -> None:
        """Value the trades a test ends with at their last price."""
        moment = day * 86_400 - 19_800 + rules.MARKET_OPEN * 60
        for symbol, held in list(self.open.items()):
            price = self._last_price(symbol, moment)
            self._closed(held, moment, day, manage.close(held.trade, price, ExitReason.TEST_END))
        closing = day * 86_400 - 19_800 + MARKET_CLOSE * 60 - 60
        for held in list(self.kept.values()):
            last = manage.close(held.trade, held.last, ExitReason.TEST_END)
            self._closed(held, closing, day, last)


def together(walks: Sequence[tuple[Walk, Sequence[Watched]]], day: int) -> None:
    """Trade one day with several setups side by side, minute by minute."""
    running = [walk.moments(day, watched) for walk, watched in walks]
    while running:
        running = [moments for moments in running if next(moments, None) is not None]
