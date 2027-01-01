"""A running setup and a past test decide alike when they see the same prices."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pytest
from desk_world import USER, Feed, World, plain, start, trades

from services.stock_filter.clock import IST
from services.trade_desk import carrying, live_candles, signals
from services.trade_desk.market import Instrument, Price
from services.trade_setups import past_candles, reasons, rules, simulate
from services.trade_setups.rules import Candles
from services.trade_setups.settings import parse_setup, rule_with, starting_setup

SYMBOLS = ("SBIN", "INFY", "TCS")
LAST = date(2026, 12, 24)
#: How far apart, in percent, the two may close. A past test closes at the level itself; the
#: engine at the next price it sees, and this test shows it only two prices a minute.
_NEAR = 0.35
#: Prices in which an opposite signal closes one trade and could start another.
SEED = 12


def random_walk(seed: int, days: list[date]) -> Candles:
    """1-minute candles that go straight from their open to their close."""
    chance = np.random.default_rng(seed)
    rows, price = [], 500.0
    for day in days:
        opens = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
        drift = chance.normal(0, 0.00015)
        for minute in range(375):
            close = price * (1 + drift + chance.normal(0, 0.0011))
            first, last = round(price * 20) / 20, round(close * 20) / 20
            when = int((opens + timedelta(minutes=minute)).timestamp())
            rows.append((when, first, max(first, last), min(first, last), last, 1000.0))
            price = close
    table = np.array(rows)
    return Candles(
        time=table[:, 0].astype(np.int64),
        open=table[:, 1],
        high=table[:, 2],
        low=table[:, 3],
        close=table[:, 4],
        volume=table[:, 5],
        minutes=1,
    )


def setup_for(name: str) -> dict[str, Any]:
    setup = plain()
    setup["entry"] = starting_setup(name, "stock")["entry"]
    setup["entry"].update(
        stocks="chosen",
        symbols=", ".join(SYMBOLS),
        with_nifty=False,
        spread_pct=0,
        first="list",
        near_limit_pct=0,
    )
    setup["exits"]["stop"].update(type="percent", value=0.6)
    setup["exits"]["target"]["value"] = 1.2
    setup["exits"]["opposite"]["on"] = True
    return parse_setup(setup, "stock")


def run_day(world: World, feed: Feed, small: dict[str, Candles], *, every_minute: bool) -> None:
    """Show the engine two prices a minute through the last day, on its feed too."""
    opens = world.now
    places = {
        symbol: list(candles.time).index(int(opens.timestamp()))
        for symbol, candles in small.items()
    }
    for minute in range(375):
        for second, field in ((4, "open"), (50, "close")):
            world.now = opens + timedelta(minutes=minute, seconds=second)
            if minute or field == "close":
                # The feed repeats its last price until the next one.
                for back in range(40 if field == "close" else 8, 0, -8):
                    world.now = opens + timedelta(minutes=minute, seconds=second - back)
                    for symbol in SYMBOLS:
                        feed.say(symbol, world.prices[symbol, "NSE"].last, None)
                world.now = opens + timedelta(minutes=minute, seconds=second)
            for symbol, candles in small.items():
                price = float(getattr(candles, field)[places[symbol] + minute])
                world.prices[symbol, "NSE"] = Price(price, price, price, price)
                feed.say(symbol, price, 1000.0 * minute + (1000 if field == "close" else 1))
            if second == 4 and (minute % 5 == 0 or every_minute):
                signals.look(USER, world.now)
            world.step(0)
            world.step(0)


@pytest.mark.parametrize(
    ("name", "extra", "first_seed", "keep_at"),
    [
        ("average_cross", "none", SEED, "15:00"),
        ("average_cross", "add", SEED, "15:00"),
        ("opening_range", "none", SEED, "15:00"),
        ("opening_range", "add", SEED, "15:00"),
        # Prices in which a trade has earned it when it is decided.
        ("average_cross", "keep", 12, "14:00"),
        ("opening_range", "keep", 7, "12:00"),
        # Candles built from live prices, after the first reading.
        ("average_cross", "live", SEED, "15:00"),
        ("opening_range", "live", SEED, "15:00"),
        # One more try after a stop loss, while the rules still agree.
        ("average_cross", "again", SEED, "15:00"),
        ("opening_range", "again", 57, "15:00"),
        # Only signals that score well.
        ("average_cross", "score", SEED, "15:00"),
        ("opening_range", "score", SEED, "15:00"),
        # One trade open on each side, and a candle that closed near its end.
        ("average_cross", "one_side", 10, "15:00"),
        ("pivot_range", "one_side", SEED, "15:00"),
    ],
)
def test_a_running_setup_makes_the_trades_of_its_past_test(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    extra: str,
    first_seed: int,
    keep_at: str,
) -> None:
    days = [day for back in range(14, -1, -1) if (day := LAST - timedelta(days=back)).weekday() < 5]
    small = {symbol: random_walk(seed, days) for seed, symbol in enumerate(SYMBOLS, first_seed)}
    large = {symbol: rules.larger(candles, 5)[0] for symbol, candles in small.items()}
    setup = setup_for(name)
    setup["exits"]["add"].update(on=extra == "add", after=0.5)
    setup["exits"]["keep"].update(on=extra == "keep", at=keep_at, most=1)
    if extra == "score":
        setup["entry"].update(first="score", least_score=55)
    if extra == "again":
        setup["entry"]["again"] = 1
        setup["exits"]["opposite"]["on"] = False
        setup["limits"]["per_stock"]["count"] = 5
        setup = parse_setup(setup, "stock")
    if extra == "one_side":
        # A signal in the minute an opposite one closes a trade waits for its place.
        setup["limits"]["same_side"].update(on=True, count=1)
        setup["entry"]["confirmations"] = [
            {**rule_with("strong_candle", within_pct=50), "candle": "5m"}
        ]
        setup = parse_setup(setup, "stock")
    monkeypatch.setattr(carrying, "daily_up", lambda *_args: True)
    number = (LAST - date(1970, 1, 1)).days
    walk = simulate.Walk(
        setup,
        {symbol: simulate.for_days(setup, candles, {number}) for symbol, candles in small.items()},
        lambda _action, _value: 1.0,
        0,
        delivery=simulate.Delivery(lambda *_args: 1.0, lambda *_args: True, lambda *_args: None),
    )
    walk.day(number, [simulate.Watched(symbol, "both", 0) for symbol in SYMBOLS])

    def closed_by_now(self: Any, instrument: Instrument, _minutes: int) -> Candles:
        candles = large[instrument[0]]
        return past_candles._take(candles, candles.time + 300 <= self.closed_by)

    monkeypatch.setattr(signals.scan, "api_key_for", lambda _user: "key")
    asked: list[int] = []

    def ask(self: Any, instrument: Instrument, minutes: int) -> Candles:
        asked.append(self.closed_by)
        return closed_by_now(self, instrument, minutes)

    monkeypatch.setattr(signals._Candles, "ask", ask)
    feed = Feed(world)
    if extra == "live":
        monkeypatch.setattr(live_candles, "newest", feed.newest)
    opens = datetime(LAST.year, LAST.month, LAST.day, 9, 15, tzinfo=IST)
    world.now = opens
    start(world, setup)
    run_day(world, feed, small, every_minute=extra == "live")

    if extra == "live":
        # The first candle comes from the broker. After that it is only asked to check.
        first = int(opens.timestamp()) + 304
        assert [at for at in asked if at % 300 == 4] == [first] * len(SYMBOLS)
        assert len(asked) > len(SYMBOLS)
        assert not feed.newest._distrusted
    tested = {(t["symbol"], t["side"], t["entry_time"] // 300): t for t in walk.trades}
    ran = {
        (
            t["symbol"],
            t["side"].lower(),
            int(t["opened_at"].replace(tzinfo=IST).timestamp()) // 300,
        ): t
        for t in trades()
        if t["status"] == "closed"
    }
    assert len(tested) >= 3
    assert bool(walk.missed.get("same_side")) is (extra == "one_side")
    assert bool(walk.missed.get("low_score")) is (extra == "score")
    assert tested.keys() == ran.keys()
    assert any(trade["why"] == reasons.AGAIN for trade in tested.values()) is (extra == "again")
    assert any(trade["more"] for trade in tested.values()) is (extra == "add")
    kept = {symbol: found.trade for symbol, found in walk.kept.items()}
    carried = {row["symbol"]: row for row in trades() if row["product"] == "CNC"}
    carried = {symbol: row for symbol, row in carried.items() if row["status"] == "open"}
    assert carried.keys() == kept.keys()
    assert bool(kept) is (extra == "keep")
    for symbol, held in kept.items():
        assert carried[symbol]["quantity"] == held.quantity
        # The engine buys a few seconds after it has sold.
        assert carried[symbol]["entry_price"] == pytest.approx(held.risk.entry_price, rel=0.003)
    for key, trade in tested.items():
        assert ran[key]["entry_price"] == pytest.approx(trade["entry_price"], abs=0.01)
        assert ran[key]["quantity"] == trade["quantity"]
        assert ran[key]["exit_reason"] == trade["exits"][-1]["reason"]
        closed = ran[key]["closed_at"].replace(tzinfo=IST).timestamp()
        assert 0 <= closed - trade["exits"][-1]["time"] < 120
        assert ran[key]["last_price"] == pytest.approx(trade["exits"][-1]["price"], rel=_NEAR / 100)
        assert ran[key]["state"]["why"] == trade["why"]


def test_a_running_setup_enters_a_crossing_in_the_minute_its_past_test_does(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    days = [day for back in range(14, -1, -1) if (day := LAST - timedelta(days=back)).weekday() < 5]
    small = {symbol: random_walk(seed, days) for seed, symbol in enumerate(SYMBOLS, SEED)}
    large = {symbol: rules.larger(candles, 5)[0] for symbol, candles in small.items()}
    setup = setup_for("opening_range")
    setup["entry"].update(when="cross", confirmations=[])
    setup["limits"]["per_stock"].update(on=True, count=1)
    setup = parse_setup(setup, "stock")
    number = (LAST - date(1970, 1, 1)).days
    walk = simulate.Walk(
        setup,
        {symbol: simulate.for_days(setup, candles, {number}) for symbol, candles in small.items()},
        lambda _action, _value: 1.0,
        0,
    )
    walk.day(number, [simulate.Watched(symbol, "both", 0) for symbol in SYMBOLS])

    def ask(self: Any, instrument: Instrument, _minutes: int) -> Candles:
        candles = large[instrument[0]]
        return past_candles._take(candles, candles.time + 300 <= self.closed_by)

    monkeypatch.setattr(signals.scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(signals._Candles, "ask", ask)
    world.now = datetime(LAST.year, LAST.month, LAST.day, 9, 15, tzinfo=IST)
    start(world, setup)
    run_day(world, Feed(world), small, every_minute=False)

    tested = {(t["symbol"], t["side"], t["entry_time"] // 60): t for t in walk.trades}
    ran = {
        (
            t["symbol"],
            t["side"].lower(),
            int(t["opened_at"].replace(tzinfo=IST).timestamp()) // 60,
        ): t
        for t in trades()
    }
    assert len(tested) == len(SYMBOLS)
    assert tested.keys() == ran.keys()
    for key, trade in tested.items():
        # The engine pays the first price it sees past the level, not the level itself.
        assert ran[key]["entry_price"] == pytest.approx(trade["entry_price"], rel=_NEAR / 100)
        assert ran[key]["state"]["why"] == trade["why"]
