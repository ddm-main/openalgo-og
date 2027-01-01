"""What one pass of the desk works on: the runs, their open trades, prices and the day's counts."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from database import trade_desk_db as store
from events.agent_events import NeedsYouEvent
from events.desk_events import SetupTradeEvent
from services.alerts.formatting import TRADE_DESK_ORIGIN
from services.risk import Side
from services.risk.day_limits import DayLimits, DayState
from services.stock_filter.clock import stored
from services.strategy_module.order_dispatch import BrokerBinding
from services.trade_desk import book, settings
from services.trade_desk.market import Instrument, Price
from services.trade_desk.orders import Account
from services.trade_setups.keeping import is_kept
from services.trade_setups.manage import Levels, Trade
from utils.event_bus import bus

Row = dict[str, Any]


def account_of(run: Mapping[str, Any], api_key: str) -> Account:
    """Where a run's orders go: its own mode and, when Live, its own broker."""
    binding = None
    if run["mode"] == "live":
        binding = BrokerBinding(run["broker"], run["account"], run["user_id"])
    return Account(run["mode"], api_key, binding)


def direction(row: Mapping[str, Any]) -> int:
    """1 for a trade that was bought to open, -1 for one that was sold."""
    return 1 if row["action"] == "BUY" else -1


def open_gain(row: Mapping[str, Any]) -> float:
    """What the part still held has made at its last price, before charges."""
    if row["entry_price"] is None or row["last_price"] is None:
        return 0.0
    return float((row["last_price"] - row["entry_price"]) * row["held"] * direction(row))


def judged(row: Mapping[str, Any]) -> Instrument:
    """Whose price decides a trade's exits: its own, or the index an option follows."""
    if row["config"].get("option", {}).get("judge_by") == "index":
        return row["signal_symbol"], row["signal_exchange"]
    return row["symbol"], row["exchange"]


#: What a trade's state holds besides its levels, kept when those change.
_NOTED = ("closing", "flip", "why", "score", "ai", "asked_ai", "no_money", "judged")


class Context:
    """One pass for one trader. Rows are kept in step with what is saved."""

    def __init__(self, user_id: str, api_key: str, now: datetime) -> None:
        self.user_id = user_id
        self.api_key = api_key
        self.now = now
        #: The same moment as the database stores times.
        self.at = stored(now)
        self.runs: dict[int, Row] = {run["id"]: run for run in store.list_runs(user_id)}
        self.trades: list[Row] = store.active_trades(user_id)
        self.prices: dict[Instrument, Price] = {}
        self.setups: dict[int, dict[str, Any]] = {}
        #: Runs whose day had already ended when the pass began.
        self.was_over: set[int] = set()
        #: Open trades whose entry rules still agreed when their candle closed.
        self.agreeing: list[Row] = []
        self.config = settings.load(user_id)

    @property
    def minute(self) -> int:
        return self.now.hour * 60 + self.now.minute

    # --- Words ---

    def say(self, run_id: int | None, words: str) -> None:
        store.add_event(self.user_id, run_id, "info", words, self.at)

    def tell(self, run_id: int, words: str, *, opened: bool = False, more: bool = False) -> None:
        """Log a trade that opened, grew or closed and send it to the trader's alert channels."""
        self.say(run_id, words)
        run = self.runs[run_id]
        bus.publish(
            SetupTradeEvent(
                username=self.user_id,
                setup=run["name"],
                mode=run["mode"],
                opened=opened,
                more=more,
                text=words,
            )
        )

    def alert(self, run_id: int | None, words: str) -> None:
        """Log a problem and send it to the trader's alert channels."""
        store.add_event(self.user_id, run_id, "problem", words, self.at)
        run = self.runs.get(run_id) if run_id is not None else None
        bus.publish(
            NeedsYouEvent(
                username=self.user_id,
                kind="failed",
                origin=TRADE_DESK_ORIGIN,
                subject="Stock and option strategies"
                if run is None
                else f"{run['name']} ({run['mode'].capitalize()})",
                text=words,
            )
        )

    def alert_once(self, row: Row, words: str) -> None:
        """Alert about a trade, unless the last thing said about it was the same."""
        if row["note"] == words[:500]:
            return
        self.change(row, note=words[:500])
        self.alert(row["run_id"], words)

    # --- Trades ---

    def change(self, row: Row, **values: Any) -> None:
        store.change_trade(row["id"], **values)
        row.update(values)

    def trade(self, row: Row) -> tuple[Trade, Levels]:
        return book.trade_from_dict(row["state"])

    def keep(self, row: Row, trade: Trade, levels: Levels) -> None:
        """Save a trade as it is managed now, if anything about it changed."""
        kept = {name: row["state"][name] for name in _NOTED if name in row["state"]}
        state = {**book.trade_to_dict(trade, levels), **kept}
        if state != row["state"]:
            self.change(row, state=state)

    def mark(self, row: Row, name: str, value: Any) -> None:
        self.change(row, state={**row["state"], name: value})

    def clock(self, row: Mapping[str, Any]) -> float:
        kind = "swing" if is_kept(row["config"]) else self.runs[row["run_id"]]["kind"]
        return book.clock(kind, self.now)

    # --- The day ---

    def day(self, run_id: int) -> DayState:
        return book.state_from_dict(self.runs[run_id]["state"])

    def limits(self, run_id: int) -> DayLimits:
        return book.limits_from_dict(self.runs[run_id]["limits"] or {})

    def set_day(self, run_id: int, state: DayState) -> None:
        stored_state = book.state_to_dict(state)
        if stored_state != self.runs[run_id]["state"]:
            store.change_run(run_id, state=stored_state)
            self.runs[run_id]["state"] = stored_state

    def of_run(self, run_id: int) -> list[Row]:
        return [row for row in self.trades if row["run_id"] == run_id]

    def today_of(self, run_id: int) -> list[Row]:
        """A run's trades that its day's limits count. Those kept for swing have their own rules."""
        return [row for row in self.of_run(run_id) if not is_kept(row["config"])]

    def section(self, run_id: int) -> settings.Section:
        return settings.section(self.config, self.runs[run_id]["kind"])

    def of_section(self, run_id: int) -> list[Row]:
        """The trades that share a run's money: the same section, in the same mode."""
        run = self.runs[run_id]
        name = settings.section_name(run["kind"])
        return [
            row
            for row in self.trades
            if row["mode"] == run["mode"]
            and settings.section_name(self.runs[row["run_id"]]["kind"]) == name
        ]

    def expected_net(self, row: Mapping[str, Any]) -> int:
        """What the desk's own trades add up to in one symbol, sold short as below zero."""
        same = ("mode", "symbol", "exchange", "product")
        return sum(
            other["held"] * direction(other)
            for other in self.trades
            if all(other[name] == row[name] for name in same)
        )

    def seconds_since(self, moment: datetime) -> float:
        return (self.at - moment) / timedelta(seconds=1)


__all__ = ["Context", "Row", "Side", "account_of", "direction", "judged", "open_gain"]
