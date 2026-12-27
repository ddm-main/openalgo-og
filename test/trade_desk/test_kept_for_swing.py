"""A running setup keeping a winning intraday trade for swing, against the made-up broker."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from desk_world import SBIN, USER, World, plain, start, trades, words

from database import trade_desk_db as store
from services.risk import Side
from services.stock_filter.clock import IST
from services.strategy_module import order_dispatch
from services.strategy_module.order_dispatch import DispatchResult
from services.trade_desk import carrying
from services.trade_setups import keeping, past_candles


@pytest.fixture
def trend(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What the daily Supertrend says, and which stocks were asked about."""
    says: dict[str, Any] = {"up": True, "asked": []}

    def daily_up(symbol: str, *_rest: Any) -> bool | None:
        says["asked"].append(symbol)
        if isinstance(says["up"], Exception):
            raise says["up"]
        return says["up"]

    monkeypatch.setattr(carrying, "daily_up", daily_up)
    return says


def keeps(**changes: Any) -> dict[str, Any]:
    setup = plain()
    setup["exits"]["target"]["on"] = False
    setup["exits"]["keep"].update(on=True, **changes)
    return setup


def begin(world: World, setup: dict[str, Any], side: Side = Side.BUY) -> int:
    """100 shares open at 100 with a stop loss 1 rupee away."""
    run_id = start(world, setup)
    world.signal(run_id, side, 100)
    world.step()
    world.step()
    assert trades()[0]["status"] == "open"
    return run_id


def day_state(run_id: int) -> dict[str, Any]:
    run = store.get_run(run_id)
    assert run is not None
    state: dict[str, Any] = run["state"]
    return state


def at(
    world: World, hour: int, minute: int, price: float, *, days: int = 0, steps: int = 3
) -> None:
    day = datetime(2026, 12, 24, hour, minute, tzinfo=IST) + timedelta(days=days)
    world.now = day
    world.price(price)
    for _ in range(steps):
        world.step()


def test_a_winning_buy_is_sold_and_bought_again_for_delivery(world, trend):
    run_id = begin(world, keeps())
    at(world, 14, 59, 101)
    assert len(world.orders) == 1
    at(world, 15, 0, 101)
    intraday, kept = trades()
    assert [(o["action"], o["product"], int(o["quantity"])) for o in world.orders.values()] == [
        ("BUY", "MIS", 100),
        ("SELL", "MIS", 100),
        ("BUY", "CNC", 100),
    ]
    assert (intraday["status"], intraday["exit_reason"]) == ("closed", "kept")
    assert (kept["status"], kept["held"], kept["entry_price"]) == ("open", 100, 101)
    risk = kept["state"]["risk"]
    assert risk["stop_price"] == pytest.approx(101 * 0.95)
    assert risk["target_price"] == pytest.approx(101 * 1.10)
    assert "bought again to keep for swing" in world.told[1]
    assert "because a winning intraday trade is kept for swing" in world.told[2]
    # The one signal is one trade of the day, and the kept one takes none of its places.
    state = day_state(run_id)
    assert (state["trades"], state["open_trades"]) == (1, 0)


def test_it_is_not_closed_with_the_days_other_trades(world, trend):
    begin(world, keeps())
    at(world, 15, 0, 101)
    at(world, 15, 14, 101)
    assert trades()[1]["status"] == "open"
    assert world.held[SBIN] == 100


@pytest.mark.parametrize(
    ("price", "side", "up", "changes"),
    [
        (100.9, Side.BUY, True, {}),
        (99, Side.SELL, True, {}),
        (101, Side.BUY, False, {}),
        (101, Side.BUY, None, {}),
        (101, Side.BUY, past_candles.CandlesUnavailable("Log in."), {}),
        (101, Side.BUY, True, {"on": False}),
    ],
)
def test_nothing_else_is_kept(world, trend, price, side, up, changes):
    trend["up"] = up
    setup = keeps()
    setup["exits"]["keep"].update(changes)
    begin(world, setup, side)
    at(world, 15, 0, price)
    (trade,) = trades()
    assert trade["status"] == "open"
    at(world, 15, 14, price)
    assert [t["exit_reason"] for t in trades()] == ["square_off"]
    assert not +world.held


def test_it_is_decided_once(world, trend):
    trend["up"] = False
    begin(world, keeps())
    at(world, 15, 0, 101, steps=6)
    assert trend["asked"] == ["SBIN"]
    assert [w for w in words() if "not kept" in w] == [
        "SBIN is not kept for swing, because its daily trend is down."
    ]


def test_no_more_than_the_most_allowed_are_kept(world, trend):
    run_id = start(world, keeps(most=1))
    infy = ("INFY", "NSE")
    world.price(100, infy)
    world.signal(run_id, Side.BUY, 100)
    world.signal(run_id, Side.BUY, 100, instrument=infy)
    world.step()
    world.step()
    world.price(102, infy)
    at(world, 15, 0, 102, steps=6)
    assert sorted((t["symbol"], t["product"]) for t in trades()) == [
        ("INFY", "MIS"),
        ("SBIN", "CNC"),
        ("SBIN", "MIS"),
    ]


def test_only_what_the_money_covers_is_bought_again(world, trend):
    setup = keeps()
    setup["quantity"]["capital"] = 10_050
    begin(world, setup)
    at(world, 15, 0, 101)
    assert (trades()[1]["held"], world.held[SBIN]) == (99, 99)


def test_shares_already_sold_for_a_part_are_not_bought_again(world, trend):
    setup = keeps()
    setup["exits"]["partial"].update(
        on=True, stop_to_entry=False, parts=[{"at_pct": 1, "share_pct": 50}]
    )
    begin(world, setup)
    at(world, 14, 0, 101.5)
    assert world.held[SBIN] == 50
    at(world, 15, 0, 101.5)
    assert (trades()[1]["held"], world.held[SBIN]) == (50, 50)


def test_a_refused_delivery_order_leaves_the_trade_closed(world, trend):
    run_id = begin(world, keeps())
    before = day_state(run_id)["trades"]
    world.now = datetime(2026, 12, 24, 15, 0, tzinfo=IST)
    world.price(101)
    world.step()
    world.refuse.add("MARKET")
    for _ in range(4):
        world.step()
    assert [t["status"] for t in trades()] == ["closed", "missed"]
    assert any("was refused: No margin." in words for words in world.alerts)
    assert not +world.held
    assert day_state(run_id)["trades"] == before == 1


def test_a_stop_loss_that_fills_first_buys_nothing_again(world, trend, monkeypatch):
    setup = keeps()
    setup["exits"]["exchange_stop"]["on"] = True
    begin(world, setup)
    assert world.sent("SL-M") == [("SELL", 100)]
    world.now = datetime(2026, 12, 24, 15, 0, tzinfo=IST)
    world.price(101)

    def too_late(*, broker_order_id: str, **_: Any) -> DispatchResult:
        world.fill(broker_order_id, price=98.9)
        return DispatchResult(ok=True, broker_order_id=broker_order_id)

    monkeypatch.setattr(order_dispatch, "cancel_order", too_late)
    for _ in range(4):
        world.step()
    (trade,) = trades()
    assert (trade["status"], trade["exit_reason"]) == ("closed", "stop")
    assert not +world.held


def kept(world: World, **changes: Any) -> int:
    run_id = begin(world, keeps(**changes))
    at(world, 15, 0, 101)
    assert trades()[1]["status"] == "open"
    return run_id


def test_the_daily_trend_turning_down_closes_it_after_the_opening(world, trend):
    kept(world)
    trend["up"] = False
    at(world, 9, 16, 103, days=4)
    assert trades()[1]["status"] == "open"
    at(world, 9, 20, 103, days=4)
    trade = trades()[1]
    assert (trade["status"], trade["exit_reason"]) == ("closed", "daily_trend")
    assert "the daily Supertrend turned down" in world.told[-1]


def test_an_unread_daily_trend_keeps_it_and_says_so(world, trend):
    kept(world)
    trend["up"] = None
    at(world, 9, 20, 103, days=4, steps=5)
    assert trades()[1]["status"] == "open"
    assert sum("could not be read" in words for words in world.alerts) == 1


def test_it_closes_after_the_days_allowed(world, trend):
    kept(world, days=4)
    at(world, 9, 20, 103, days=3)
    assert trades()[1]["status"] == "open"
    at(world, 9, 20, 103, days=4)
    assert trades()[1]["exit_reason"] == "time_limit"


def test_its_loss_is_not_counted_as_a_stop_loss_of_the_day(world, trend):
    run_id = kept(world)
    at(world, 9, 30, 90, days=4)
    assert trades()[1]["exit_reason"] == "stop"
    state = day_state(run_id)
    assert (state["stops"], state["realized"], state["open_trades"]) == (0, 0, 0)


def test_a_new_signal_in_a_kept_stock_opens_nothing(world, trend):
    run_id = kept(world)
    world.now = datetime(2026, 12, 28, 10, 0, tzinfo=IST)
    world.signal(run_id, Side.BUY, 101)
    world.signal(run_id, None, 101, against_buy=True)
    world.step()
    world.step()
    assert [t["status"] for t in trades()] == ["closed", "open"]


def test_a_day_that_ended_keeps_nothing(world, trend):
    setup = keeps()
    setup["limits"]["profit"].update(on=True, rupees=50)
    begin(world, setup)
    at(world, 14, 50, 101)
    at(world, 15, 0, 101)
    assert len(trades()) == 1


def test_stopping_the_setup_closes_it(world, trend):
    run_id = kept(world)
    store.ask_stop(USER, run_id)
    at(world, 15, 5, 101)
    assert trades()[1]["exit_reason"] == "by_hand"
    assert not +world.held


def test_the_supertrend_needs_enough_days():
    assert keeping.daily_up(past_candles.clean([], past_candles.WHOLE_DAY)) is None
