"""A running setup and a past test decide alike when they see the same prices."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pytest
from desk_world import USER, World, plain, start, trades

from services.stock_filter.clock import IST
from services.trade_desk import signals
from services.trade_desk.market import Instrument, Price
from services.trade_setups import past_candles, rules, simulate
from services.trade_setups.rules import Candles
from services.trade_setups.settings import parse_setup, starting_setup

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
        stocks="chosen", symbols=", ".join(SYMBOLS), with_nifty=False, spread_pct=0, first="list"
    )
    setup["exits"]["stop"].update(type="percent", value=0.6)
    setup["exits"]["target"]["value"] = 1.2
    setup["exits"]["opposite"]["on"] = True
    return parse_setup(setup, "stock")


@pytest.mark.parametrize("name", ["average_cross", "opening_range"])
def test_a_running_setup_makes_the_trades_of_its_past_test(
    world: World, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    days = [day for back in range(14, -1, -1) if (day := LAST - timedelta(days=back)).weekday() < 5]
    small = {symbol: random_walk(seed, days) for seed, symbol in enumerate(SYMBOLS, SEED)}
    large = {symbol: rules.larger(candles, 5)[0] for symbol, candles in small.items()}
    setup = setup_for(name)
    number = (LAST - date(1970, 1, 1)).days
    walk = simulate.Walk(
        setup,
        {symbol: simulate.for_days(setup, candles, {number}) for symbol, candles in small.items()},
        lambda _action, _value: 1.0,
        0,
    )
    walk.day(number, [simulate.Watched(symbol, "both", 0) for symbol in SYMBOLS])

    def closed_by_now(self: Any, instrument: Instrument, _minutes: int) -> Candles:
        candles = large[instrument[0]]
        return past_candles._take(candles, candles.time + 300 <= self.closed_by)

    monkeypatch.setattr(signals.scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(signals._Candles, "_load", closed_by_now)
    opens = datetime(LAST.year, LAST.month, LAST.day, 9, 15, tzinfo=IST)
    world.now = opens
    start(world, setup)
    places = {
        symbol: list(candles.time).index(int(opens.timestamp()))
        for symbol, candles in small.items()
    }
    for minute in range(375):
        for second, field in ((4, "open"), (50, "close")):
            world.now = opens + timedelta(minutes=minute, seconds=second)
            for symbol, candles in small.items():
                price = float(getattr(candles, field)[places[symbol] + minute])
                world.prices[symbol, "NSE"] = Price(price, price, price, price)
            if second == 4 and minute % 5 == 0:
                signals.look(USER, world.now)
            world.step(0)
            world.step(0)

    tested = {(t["symbol"], t["side"], t["entry_time"] // 300): t for t in walk.trades}
    ran = {
        (
            t["symbol"],
            t["side"].lower(),
            int(t["opened_at"].replace(tzinfo=IST).timestamp()) // 300,
        ): t
        for t in trades()
    }
    assert len(tested) >= 3
    assert tested.keys() == ran.keys()
    for key, trade in tested.items():
        assert ran[key]["entry_price"] == pytest.approx(trade["entry_price"], abs=0.01)
        assert ran[key]["exit_reason"] == trade["exits"][-1]["reason"]
        closed = ran[key]["closed_at"].replace(tzinfo=IST).timestamp()
        assert 0 <= closed - trade["exits"][-1]["time"] < 120
        assert ran[key]["last_price"] == pytest.approx(trade["exits"][-1]["price"], rel=_NEAR / 100)
        assert ran[key]["state"]["why"] == trade["why"]
