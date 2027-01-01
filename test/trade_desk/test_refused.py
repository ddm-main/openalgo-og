"""What a trade the AI refused would have made, from the candles that came after it."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import numpy as np
import pytest
from desk_world import USER, World, plain, start

from database import trade_desk_db as store
from services.stock_filter import scan
from services.stock_filter.clock import IST
from services.trade_desk import refused
from services.trade_setups import past_candles
from services.trade_setups.rules import Candles

SQUARE_OFF = 15 * 60 + 10
Bar = tuple[float, float, float, float]


def day_of(*bars: Bar, start_at: int = 10 * 60) -> Candles:
    """5-minute candles from a minute of the day on, each as open, high, low and close."""
    midnight = int(datetime(2026, 12, 24, tzinfo=IST).timestamp())
    minute = np.array([start_at + 5 * place for place in range(len(bars))])
    price = np.array(bars, dtype=float)
    return Candles(
        minutes=5,
        time=midnight + minute * 60,
        open=price[:, 0],
        high=price[:, 1],
        low=price[:, 2],
        close=price[:, 3],
        volume=np.full(len(bars), 1000.0),
    )


def asked(action: str = "BUY", **changes: Any) -> dict[str, Any]:
    stop, target = (99.0, 102.0) if action == "BUY" else (101.0, 98.0)
    return {
        "at": datetime(2026, 12, 24, 10, 5, 8),
        "action": action,
        "price": 100.0,
        "stop": stop,
        "target": target,
        "quantity": 10,
        **changes,
    }


BEFORE: Bar = (100, 105, 95, 100)
QUIET: Bar = (100, 100.5, 99.5, 100.2)


@pytest.mark.parametrize(
    ("action", "bars", "made"),
    [
        ("BUY", [QUIET, (100, 102.5, 99.5, 102)], 20),
        ("BUY", [QUIET, (100, 100.5, 98.5, 99)], -10),
        # Both in one candle: the worse one counts.
        ("BUY", [(100, 103, 98, 101)], -10),
        # It opened below the stop loss, so that is where it was sold.
        ("BUY", [QUIET, (97, 98, 96, 97)], -30),
        ("SELL", [QUIET, (100, 100.5, 97.5, 98)], 20),
        ("SELL", [QUIET, (103, 104, 102, 103)], -30),
        # Neither was reached: it ends at the last price.
        ("BUY", [QUIET, QUIET], 2),
    ],
)
def test_it_ends_at_the_first_level_reached(action: str, bars: list[Bar], made: float) -> None:
    found = refused.outcome(asked(action), day_of(BEFORE, *bars), SQUARE_OFF, lambda *_: 0)
    assert found == pytest.approx(made)


def test_charges_of_both_orders_come_off() -> None:
    paid: list[tuple[str, float]] = []

    def charge_for(action: str, value: float) -> float:
        paid.append((action, value))
        return 1.5

    candles = day_of(BEFORE, (100, 102.5, 99.5, 102))
    assert refused.outcome(asked(), candles, SQUARE_OFF, charge_for) == pytest.approx(17)
    assert paid == [("BUY", 1000), ("SELL", 1020)]


def test_nothing_after_the_square_off_counts() -> None:
    late = asked(at=datetime(2026, 12, 24, 15, 5, 8))
    candles = day_of(QUIET, (100, 110, 100, 110), start_at=15 * 60 + 5)
    assert refused.outcome(late, candles, SQUARE_OFF, lambda *_: 0) == pytest.approx(2)
    after = day_of(QUIET, start_at=15 * 60 + 10)
    assert refused.outcome(late, after, SQUARE_OFF, lambda *_: 0) is None


def refusal(world: World, run_id: int, answer: str = "skip") -> None:
    store.add_opinion(
        {
            **asked(),
            "user_id": USER,
            "run_id": run_id,
            "mode": "sandbox",
            "symbol": "SBIN",
            "exchange": "NSE",
            "answer": answer,
        }
    )


def test_each_refusal_is_worked_out_once(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    loads: list[tuple[Any, date]] = []

    def load(stock: Any, first: date, last: date, _key: str) -> Candles:
        assert first == last
        loads.append((stock, first))
        return day_of(BEFORE, (100, 102.5, 99.5, 102))

    monkeypatch.setattr(past_candles, "load", load)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(refused.cost, "charges", lambda _kind: lambda *_: 0)
    run_id = start(world, plain())
    setup_id = store.runs_of(USER)[run_id][1]
    refusal(world, run_id)
    refusal(world, run_id, "take")
    for _ in range(2):
        refused.work_out(USER, world.now)
    assert loads == [(("NSE", "SBIN", 5), date(2026, 12, 24))]
    assert [
        (row["answer"], row["would_have_made"]) for row in store.opinions_of(USER, setup_id)
    ] == [
        ("take", None),
        ("skip", 20),
    ]


def test_a_swing_refusal_has_no_result(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    run_id = start(world, plain("swing"), kind="swing")
    refusal(world, run_id)
    refused.work_out(USER, world.now)
    assert store.refusals_to_follow(USER, datetime(2026, 12, 1)) == []
    ((row),) = store.opinions_of(USER, store.runs_of(USER)[run_id][1])
    assert row["would_have_made"] is None


def test_a_logged_out_broker_leaves_it_waiting(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def load(*_: Any) -> Candles:
        raise past_candles.CandlesUnavailable("Log in to your broker.")

    monkeypatch.setattr(past_candles, "load", load)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    refusal(world, start(world, plain()))
    with pytest.raises(past_candles.CandlesUnavailable):
        refused.work_out(USER, world.now)
    assert len(store.refusals_to_follow(USER, datetime(2026, 12, 1))) == 1
