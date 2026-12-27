"""A made-up broker for the running setups: it takes orders, fills them and holds positions."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from database import trade_desk_db as store
from database import trade_setups_db
from services.risk import Side
from services.stock_filter.clock import IST
from services.strategy_module.order_dispatch import DispatchResult, OrderStatusResult
from services.trade_desk import desk, live_candles, signals
from services.trade_desk.context import Context
from services.trade_desk.market import Price
from services.trade_desk.signals import Reading
from services.trade_setups.manage import Levels
from services.trade_setups.settings import starting_setup

USER = "me"
SBIN = ("SBIN", "NSE")


class World:
    """The market, the broker's account and the clock."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 24, 10, 0, tzinfo=IST)
        self.prices: dict[tuple[str, str], Price] = {}
        self.held: Counter[tuple[str, str]] = Counter()
        self.positions_readable = True
        self.orders: dict[str, dict[str, Any]] = {}
        #: Orders to refuse, or to leave unanswered, by kind of price.
        self.refuse: set[str] = set()
        self.silent: set[str] = set()
        #: Whether an order that got no answer reached the broker all the same.
        self.silent_arrives = False
        self.alerts: list[str] = []
        #: What was sent about trades that opened or closed.
        self.told: list[str] = []

    # --- The broker ---

    def place(
        self, *, mode: str, api_key: str, order: dict[str, Any], binding: Any
    ) -> DispatchResult:
        kind = order["pricetype"]
        if kind in self.refuse:
            return DispatchResult(ok=False, response={}, error="No margin.")
        if kind in self.silent:
            if self.silent_arrives:
                self._hold(order, int(order["quantity"]))
            return DispatchResult(ok=False, error="Live order placement failed")
        name = f"O{len(self.orders) + 1}"
        self.orders[name] = {**order, "id": name, "status": "open", "filled": 0, "mode": mode}
        if kind == "MARKET":
            self.fill(name)
        return DispatchResult(ok=True, broker_order_id=name, response={})

    def _hold(self, order: dict[str, Any], quantity: int) -> None:
        sign = 1 if order["action"] == "BUY" else -1
        self.held[order["symbol"], order["exchange"]] += sign * quantity

    def fill(self, name: str, quantity: int | None = None, price: float | None = None) -> None:
        order = self.orders[name]
        quantity = int(order["quantity"]) if quantity is None else quantity
        order["filled"] += quantity
        order["average"] = price or self.prices[order["symbol"], order["exchange"]].last
        if order["filled"] == int(order["quantity"]):
            order["status"] = "complete"
        self._hold(order, quantity)

    def status(self, *, broker_order_id: str, **_: Any) -> OrderStatusResult:
        order = self.orders[broker_order_id]
        return OrderStatusResult(
            ok=True,
            order={
                "order_status": order["status"],
                "average_price": order.get("average", 0),
                "filled_quantity": order["filled"],
            },
        )

    def cancel(self, *, broker_order_id: str, **_: Any) -> DispatchResult:
        order = self.orders[broker_order_id]
        if order["status"] == "open":
            order["status"] = "cancelled"
        return DispatchResult(ok=True, broker_order_id=broker_order_id)

    def net(self, *_: Any) -> Counter[tuple[str, str]] | None:
        return Counter(self.held) if self.positions_readable else None

    # --- Driving it ---

    def price(self, last: float, instrument: tuple[str, str] = SBIN) -> None:
        self.prices[instrument] = Price(last, last - 0.05, last + 0.05, last)

    def step(self, seconds: float = 3) -> None:
        """Let time pass and run one pass of the desk, as its clock does."""
        self.now += timedelta(seconds=seconds)
        ctx = Context(USER, "key", self.now)
        desk._pass(ctx)
        desk._end_stopped(ctx)
        store.db_session.remove()

    def signal(self, run_id: int, side: Side | None, price: float, **changes: Any) -> None:
        at = self.now.replace(tzinfo=None)
        values: dict[str, Any] = {
            "run_id": run_id,
            "instrument": SBIN,
            "side": side,
            "price": price,
            "at": at,
            "until": at + timedelta(minutes=5),
            "levels": Levels(range_high=price * 1.01, range_low=price * 0.99),
            "against_buy": False,
            "against_sell": False,
            "line": None,
        }
        signals.found.append((Reading(**{**values, **changes}),))

    def sent(self, *pricetypes: str) -> list[tuple[str, int]]:
        return [
            (order["action"], int(order["quantity"]))
            for order in self.orders.values()
            if order["pricetype"] in (pricetypes or ("MARKET", "LIMIT"))
        ]


def plain(kind: str = "stock") -> dict[str, Any]:
    """A setup with a 1% stop, a 2% target, 100 shares, and nothing else that would act."""
    setup = starting_setup("average_cross", kind)
    setup["exits"]["stop"].update(type="percent", value=1)
    setup["exits"]["target"].update(on=True, type="percent", value=2)
    for name in ("trail", "partial", "to_entry", "opposite", "time_limit", "exchange_stop"):
        setup["exits"][name]["on"] = False
    if kind != "option":
        setup["quantity"].update(method="fixed", shares=100, capital=1_000_000, most_in_one_pct=100)
        setup["entry"].update(stocks="chosen", symbols="SBIN, INFY")
    if kind == "stock":
        setup["entry"]["near_limit_pct"] = 0
    setup["limits"]["loss"].update(by="rupees", rupees=100_000)
    for name, group in setup["limits"].items():
        if isinstance(group, dict) and "on" in group:
            setup["limits"][name]["on"] = False
    return setup


def start(world: World, setup: dict[str, Any], kind: str = "stock", mode: str = "sandbox") -> int:
    from services.trade_setups.settings import parse_setup

    at = world.now.replace(tzinfo=None)
    name = f"Setup {len(trade_setups_db.list_setups(USER, kind)) + 1}"
    setup_id = trade_setups_db.save_setup(USER, kind, name, parse_setup(setup, kind), at)
    assert setup_id is not None
    run_id = store.start_run(
        {
            "user_id": USER,
            "kind": kind,
            "setup_id": setup_id,
            "name": name,
            "mode": mode,
            "broker": "kotak" if mode == "live" else "",
            "state": {},
            "started_at": at,
        }
    )
    assert run_id is not None
    # Tests of one setup leave the section's own limits out of the way.
    wide = {"stock_money": 10_000_000, "option_money": 10_000_000, "stock_open": 50}
    store.save_settings(USER, {"total_on": False, "option_open": 50, **wide})
    return run_id


def trades() -> list[dict[str, Any]]:
    rows = store.db_session.query(store.DeskTrade).order_by(store.DeskTrade.id)
    return [store._dict(row) for row in rows]


def words() -> list[str]:
    return [event["text"] for event in reversed(store.list_events(USER))]


class Feed:
    """A price feed that says what it is told, on the world's clock."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.callbacks: dict[str, list[Any]] = {"market_data": [], "auth": []}
        self.refuse: set[str] = set()
        self.heard: set[tuple[str, str]] = set()
        self.live = live_candles.LiveCandles(lambda _key: self, lambda: world.now.timestamp())
        self.newest = live_candles.Newest(self.live)

    def register_callback(self, event_type: str, callback: Any) -> None:
        self.callbacks[event_type].append(callback)

    def subscribe(self, symbols: list[dict[str, str]], mode: str) -> dict[str, Any]:
        assert mode == "Quote"
        rows = []
        for row in symbols:
            taken = row["symbol"] not in self.refuse
            if taken:
                self.heard.add((row["symbol"], row["exchange"]))
            rows.append({**row, "status": "success" if taken else "error"})
        return {"subscriptions": rows}

    def unsubscribe(self, symbols: list[dict[str, str]], mode: str) -> dict[str, Any]:
        assert mode == "Quote"
        self.heard -= {(row["symbol"], row["exchange"]) for row in symbols}
        return {}

    def say(
        self, symbol: str, price: float, volume: float | None, exchange: str = "NSE", **extra: Any
    ) -> None:
        """One price, sent only to a feed that was asked for it."""
        if (symbol, exchange) not in self.heard:
            return
        data = {"ltp": price, **extra} | ({} if volume is None else {"volume": volume})
        for callback in self.callbacks["market_data"]:
            callback({"symbol": symbol, "exchange": exchange, "data": data})

    def sign_in(self) -> None:
        """A new connection, which carries no subscriptions."""
        self.heard.clear()
        for callback in self.callbacks["auth"]:
            callback({"status": "success"})
