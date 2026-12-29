"""A stock's chart as one setup sees it: its candles and lines, signals, trades and what comes next."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np

from database import stock_filter_db, trade_setups_db
from database import trade_desk_db as store
from services.risk import Side
from services.stock_filter import scan
from services.stock_filter.clock import IST, iso, stored
from services.trade_desk import history, live_candles, signals
from services.trade_desk.market import Instrument
from services.trade_setups import chart, past_candles, simulate
from services.trade_setups.manage import Levels
from services.trade_setups.prepared import Prepared, prepare
from services.trade_setups.request import day_number
from services.trade_setups.rules import MARKET_OPEN, Candles, larger
from services.trade_setups.settings import CANDLE_MINUTES, SetupError, complete, parse_setup
from utils.thread_safe_cache import LockedTTLCache
from utils.trading_calendar import is_trading_day, prev_trading_day

_WARM_UP_DAYS = 50
_SWING_WARM_UP_DAYS = 300
#: Daily candles the chart opens on for a setup that holds for days.
_SWING_SHOWN = 90
#: From this hour the day's candles no longer change, so they are saved like any past day's.
_DAY_IS_OVER = 16
#: How long after its candle a trade may still be that signal's.
_SAME_SIGNAL = timedelta(minutes=10)

#: Today's candles as the broker gave them, by stock and the newest candle there should be, so
#: that pages looking again within a candle do not ask the broker again.
_today: LockedTTLCache = LockedTTLCache(maxsize=64, ttl=90)


@dataclass(frozen=True, slots=True)
class _Listed:
    """How a stock stands on the day's list: the side it may trade, and since when."""

    allowed: str
    since: datetime | None


def today_candles(
    instrument: Instrument, minutes: int, now: datetime, api_key: str
) -> Candles | None:
    """A stock's candles up to now: those the running setups read, else the broker's."""
    closed_by = int(now.timestamp())
    seen = live_candles.newest.look(instrument, minutes, closed_by)
    if seen is not None:
        return seen
    symbol, exchange = instrument
    stock = (exchange, symbol, minutes)
    if now.hour >= _DAY_IS_OVER:
        first = prev_trading_day(now.date()) - timedelta(days=_WARM_UP_DAYS)
        return past_candles.load(stock, first, now.date(), api_key)

    def ask() -> Candles | None:
        before = prev_trading_day(now.date())
        past = past_candles.load(stock, before - timedelta(days=_WARM_UP_DAYS), before, api_key)
        if past is None:
            return None
        return past_candles.with_today(stock, past, now.date(), closed_by, api_key)

    return _today.get_or_load(
        (stock, closed_by // (minutes * 60)), ask, should_cache=lambda found: found is not None
    )


def _candles(
    setup: Mapping[str, Any], kind: str, instrument: Instrument, day: date, now: datetime, key: str
) -> Candles | None:
    """A stock's candles up to the end of a day, or up to now, in the size the setup trades on."""
    symbol, exchange = instrument
    if kind == "swing":
        last = day if day < now.date() else prev_trading_day(now.date())
        whole = (exchange, symbol, past_candles.WHOLE_DAY)
        return past_candles.load(whole, last - timedelta(days=_SWING_WARM_UP_DAYS), last, key)
    size = CANDLE_MINUTES[setup["entry"]["candle"]]
    minutes = 5 if size % 5 == 0 else 1
    if day == now.date():
        base = today_candles(instrument, minutes, now, key)
    else:
        first = day - timedelta(days=_WARM_UP_DAYS)
        base = past_candles.load((exchange, symbol, minutes), first, day, key)
    if base is None or not len(base) or size == minutes:
        return base
    grouped, finished = larger(base, size)
    # The last one may still be open, and a setup reads it only once it has closed.
    return past_candles.first_of(grouped, int(finished[-1]) + 1)


def levels(
    setup: Mapping[str, Any], kind: str, instrument: Instrument, now: datetime, api_key: str
) -> Levels:
    """What a setup's stop loss may need for a trade opened now; empty without candles."""
    candles = _candles(setup, kind, instrument, now.date(), now, api_key)
    if candles is None or not len(candles):
        return Levels()
    return signals.levels_of(prepare(setup, candles))


def _listed(run: Mapping[str, Any], setup: Mapping[str, Any], symbol: str, day: date) -> _Listed:
    if run["kind"] == "option" or setup["entry"]["stocks"] == "chosen":
        allowed = signals.watched(run, setup, day)
        return _Listed(
            next((may for (name, _x), may in allowed.items() if name == symbol), ""), None
        )
    kind = "swing" if run["kind"] == "swing" else "stock"
    found = stock_filter_db.get_list(run["user_id"], day, kind)
    for row in () if found is None else found["stocks"]:
        if row["symbol"] == symbol and not row["removed"]:
            return _Listed(row["side"], None if kind == "swing" else row["joined_at"])
    return _Listed("", None)


def _trades(user_id: str, setup: Mapping[str, Any], symbol: str, day: date) -> list[dict[str, Any]]:
    """The setup's own trades in a stock on a day."""
    runs = {run_id for run_id, run in store.runs_of(user_id).items() if run[1] == setup["id"]}
    return [
        trade
        for trade in history.trades_on(user_id, [setup["kind"]], day)
        if trade["run_id"] in runs and trade["signal_symbol"] == symbol
    ]


def _side(value: str) -> str:
    return "buy" if value == Side.BUY.value else "sell"


@dataclass(frozen=True, slots=True)
class _Day:
    """What decides whether a signal of the day became a trade."""

    setup: Mapping[str, Any]
    symbol: str
    kind: str
    listed: _Listed
    #: When the setup's present run began, or None when it is not running.
    started: datetime | None
    trades: Sequence[Mapping[str, Any]]
    events: Sequence[Mapping[str, Any]]

    def said(self, seen: chart.Seen, at: datetime) -> tuple[bool, str]:
        """Whether a signal was traded, and what became of it, in the trader's words."""
        side = "buy" if seen.side is Side.BUY else "sell"
        for trade in self.trades:
            opened = trade["opened_at"]
            if opened is None or _side(trade["side"]) != side:
                continue
            after = datetime.fromisoformat(opened).replace(tzinfo=None) - at
            if timedelta() <= after <= _SAME_SIGNAL:
                return True, "Traded."
        if self.listed.allowed not in ("both", side):
            if not self.listed.allowed:
                return False, "Not traded: the stock is not on this day's list."
            return False, f"Not traded: the list has this stock for a {self.listed.allowed} only."
        minute = at.hour * 60 + at.minute
        if self.kind != "swing" and not simulate.may_enter_at(self.setup["times"], minute):
            return False, "Not traded: outside the times you allow for new trades."
        if self.listed.since is not None and at < self.listed.since:
            return (
                False,
                f"Not traded: the stock joined the list later, at {self.listed.since:%H:%M}.",
            )
        if self.started is None:
            return False, "Not traded: the strategy is not running."
        if at < self.started:
            return (
                False,
                f"Not traded: the strategy was started later, on {self.started:%d %b at %H:%M}.",
            )
        for event in self.events:
            if timedelta() <= event["at"] - at <= _SAME_SIGNAL and (
                f"signal in {self.symbol} not traded" in event["text"]
            ):
                return False, event["text"]
        return False, "Not traded: another trade, a limit or the day's rules kept it out."


def _columns(candles: Candles) -> dict[str, list[float]]:
    names = ("time", "open", "high", "low", "close", "volume")
    return {name: getattr(candles, name).tolist() for name in names}


def _opens_on(candles: Candles, day: date, kind: str) -> tuple[int, int]:
    """The first candle in view when the chart opens, and the first whose signals are told."""
    if kind == "swing":
        first = max(0, len(candles) - _SWING_SHOWN)
        return first, first
    days = candles.day
    told = int(np.searchsorted(days, day_number(day)))
    # The session before it too, so the lines can be seen coming.
    before = int(np.searchsorted(days, days[told - 1])) if told > 0 else 0
    return before, told


def _next(
    setup: Mapping[str, Any], candles: Candles, listed: _Listed, now: datetime, kind: str
) -> dict[str, Any] | None:
    """What the next candle has to do for a trade, or None when no more can open today."""
    size = candles.minutes * 60
    minute = now.hour * 60 + now.minute
    if kind == "swing":
        closes = None
    else:
        closes_at = datetime.fromtimestamp(int(candles.time[-1]) + 2 * size, IST)
        closes = closes_at.isoformat()
        at = closes_at.hour * 60 + closes_at.minute
        if minute >= signals.MARKET_CLOSE or not simulate.may_enter_at(setup["times"], at):
            return None
    entry = setup["entry"]
    wanted = {
        Side.BUY: listed.allowed in ("both", "buy") and entry["direction"] != "sell",
        Side.SELL: listed.allowed in ("both", "sell") and entry["direction"] != "buy",
    }
    prices = {
        side: chart.next_price(entry["trigger"], candles, side) if may else None
        for side, may in wanted.items()
    }
    return {
        "closes_at": closes,
        "may_buy": wanted[Side.BUY],
        "may_sell": wanted[Side.SELL],
        "buy_above": prices[Side.BUY],
        "sell_below": prices[Side.SELL],
    }


def _agrees(prepared: Prepared) -> str | None:
    """The side every entry rule agrees with now, whenever that began."""
    side = simulate.agreed_side(prepared, -1)
    return None if side is None else _side(side.value)


def view(user_id: str, setup_id: int, symbol: str, day: date, now: datetime) -> dict[str, Any]:
    """What a setup sees on a stock on a day.

    Raises:
        SetupError: When the setup, the stock or the day cannot be shown; the message is for the
            trader.
        ScanError: When there is no API key yet.
        CandlesUnavailable: When the broker is not logged in.
    """
    saved = trade_setups_db.get_setup(user_id, setup_id)
    if saved is None:
        raise SetupError("That strategy is no longer saved. Reload the page.")
    if day > now.date() or not is_trading_day(day):
        raise SetupError("Choose a trading day up to today.")
    kind = saved["kind"]
    setup = parse_setup(complete(saved["config"], kind), kind)
    # As the desk would see it if it ran, so a setup that is off can be looked at too.
    as_run = {"kind": kind, "user_id": user_id}
    exchange = signals.INDEXES[symbol][1] if symbol in signals.INDEXES else "NSE"
    candles = _candles(setup, kind, (symbol, exchange), day, now, scan.api_key_for(user_id))
    if candles is None or not len(candles):
        raise SetupError(f"Your broker sent no prices for {symbol} on that day. Try again later.")
    first, told = _opens_on(candles, day, kind)
    if told >= len(candles):
        raise SetupError("The first candle of the day has not closed yet. Look again in a minute.")
    prepared = prepare(setup, candles)
    listed = _listed(as_run, setup, symbol, day)
    runs = [run for run in store.list_runs(user_id) if run["setup_id"] == setup_id]
    trades = _trades(user_id, saved, symbol, day)
    looked = _Day(
        setup,
        symbol,
        kind,
        listed,
        min((run["started_at"] for run in runs), default=None),
        trades,
        store.list_events(user_id),
    )
    seen = []
    for each in chart.signals(setup, prepared, told):
        # A crossing is dated by its candle's start, because the moment within it is not known.
        moment = int(candles.time[each.index]) + (0 if each.crossed else candles.minutes * 60)
        at = stored(datetime.fromtimestamp(moment, IST))
        traded, words = looked.said(each, at)
        seen.append(
            {
                "time": int(candles.time[each.index]),
                "at": iso(at),
                "side": "buy" if each.side is Side.BUY else "sell",
                "price": round(each.price, 2),
                "why": each.why,
                "traded": traded,
                "said": words,
            }
        )
    today = day == now.date()
    return {
        "symbol": symbol,
        "strategy": saved["name"],
        "kind": kind,
        "minutes": candles.minutes,
        "day": day.isoformat(),
        "day_starts": int(candles.time[told]),
        # Every loaded candle is sent, so the trader can scroll back past the opening view.
        "view_from": int(candles.time[first]),
        "candles": _columns(candles),
        "lines": [
            {
                "label": line.label,
                "pane": line.pane,
                "values": [None if value != value else value for value in line.values.tolist()],  # noqa: PLR0124 - only a blank differs from itself
            }
            for line in chart.lines(setup, candles, prepared)
        ],
        "signals": seen,
        "trades": trades,
        "conditions": chart.conditions(setup["entry"], candles),
        "agrees": _agrees(prepared),
        "listed_for": listed.allowed,
        "running": [run["mode"] for run in runs],
        "next": _next(setup, candles, listed, now, kind) if today else None,
        "first_entry": setup["times"]["first_entry"],
        "last_entry": setup["times"].get("last_entry"),
        "opens": MARKET_OPEN,
    }
