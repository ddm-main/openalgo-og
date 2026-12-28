"""Orders the trader places from the stock list, managed by a running strategy."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from desk_world import USER, World, plain, start, trades, words
from test_routes import client  # noqa: F401 - `client` is a fixture

from services.risk import Side
from services.stock_filter import scan
from services.trade_desk import by_hand, opening, watching
from services.trade_setups.manage import Levels
from services.trade_setups.settings import SetupError

ORDERS = "/trade-desk/api/orders"


@pytest.fixture(autouse=True)
def quiet(world: World, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(watching, "levels", lambda *_: Levels(atr=2.0))
    by_hand._asked.clear()
    by_hand._placing.clear()
    yield
    by_hand._asked.clear()
    by_hand._placing.clear()


def running(world: World, setup: dict[str, Any] | None = None, **more: Any) -> int:
    run_id = start(world, setup or plain(), **more)
    world.step()
    return run_id


def body(run_id: int, **changes: Any) -> dict[str, Any]:
    asked = {"run_id": run_id, "symbol": "SBIN", "side": "buy"}
    return {**asked, "stop_pct": None, "target_pct": None, "quantity": None, **changes}


def test_a_plan_shows_the_strategys_own_numbers_and_sends_nothing(client, world):  # noqa: F811
    run_id = running(world)
    plan = client.post(f"{ORDERS}/plan", json=body(run_id)).json["data"]
    assert plan == {
        "refused": None,
        "price": 100.0,
        "quantity": 100,
        "amount": 10_000.0,
        "stop": 99.0,
        "stop_pct": 1.0,
        "target": 102.0,
        "target_pct": 2.0,
        "risk": 100.0,
    }
    world.step()
    assert (world.sent(), trades()) == ([], [])


def test_a_stop_loss_the_strategy_reads_from_the_chart_is_worked_out(client, world):  # noqa: F811
    setup = plain()
    setup["exits"]["stop"].update(type="atr", value=1.5)
    plan = client.post(f"{ORDERS}/plan", json=body(running(world, setup))).json["data"]
    assert (plan["stop"], plan["stop_pct"], plan["risk"]) == (97.0, 3.0, 300.0)


def test_a_confirmed_order_is_placed_with_the_numbers_shown(client, world):  # noqa: F811
    run_id = running(world)
    asked = body(run_id, side="sell", stop_pct=2, target_pct=4, quantity=30)
    assert client.post(ORDERS, json=asked).status_code == 202
    desk = "/trade-desk/api/desk?kinds=stock,swing"
    assert client.get(desk).json["data"]["ordered"] == ["SBIN"]
    # The page asks; only the desk's own pass sends.
    assert world.sent() == []
    world.step()
    assert world.sent() == [("SELL", 30)]
    assert client.get(desk).json["data"]["ordered"] == []
    world.step()
    (row,) = trades()
    assert (row["run_id"], row["status"], row["mode"]) == (run_id, "open", "sandbox")
    assert (row["held"], row["first_stop"], row["state"]["risk"]["target_price"]) == (30, 102, 96)
    assert any("because you placed it yourself" in line for line in words())
    # And it is placed once.
    world.step()
    assert world.sent() == [("SELL", 30)]


def test_the_strategy_closes_what_was_placed_by_hand(client, world):  # noqa: F811
    run_id = running(world)
    client.post(ORDERS, json=body(run_id, stop_pct=1, quantity=10))
    world.step()
    world.step()
    world.price(98.9)
    world.step()
    world.step()
    (row,) = trades()
    assert (row["status"], row["exit_reason"]) == ("closed", "stop")


def test_asking_twice_places_one_order(client, world):  # noqa: F811
    asked = body(running(world), stop_pct=1, quantity=10)
    assert client.post(ORDERS, json=asked).status_code == 202
    again = client.post(ORDERS, json=asked)
    assert (again.status_code, again.json["message"]) == (400, "This order is already on its way.")
    world.step()
    assert world.sent() == [("BUY", 10)]


def test_an_order_is_checked_again_when_it_is_placed(client, world):  # noqa: F811
    run_id = running(world)
    client.post(ORDERS, json=body(run_id, stop_pct=1, quantity=10))
    # A signal of the same strategy got there between the confirmation and the desk's pass.
    world.signal(run_id, Side.BUY, 100)
    by_hand_order = by_hand._asked.pop(USER)
    world.step()
    by_hand._asked[USER] = by_hand_order
    world.step()
    assert world.sent() == [("BUY", 100)]
    assert words()[-1] == (
        "Your buy order for SBIN was not placed: this strategy already has a trade in it."
    )


def test_an_order_the_desk_did_not_reach_in_time_is_not_sent(client, world):  # noqa: F811
    client.post(ORDERS, json=body(running(world), stop_pct=1, quantity=10))
    world.step(61)
    assert world.sent() == []
    assert "was not placed: the signal is too old." not in words()[-1]
    assert "was not placed: it waited too long" in words()[-1]


def test_another_quantity_is_never_sent_in_place_of_the_confirmed_one(client, world):  # noqa: F811
    setup = plain()
    setup["quantity"].update(capital=5_000)
    run_id = running(world, setup)
    plan = client.post(f"{ORDERS}/plan", json=body(run_id, quantity=80)).json["data"]
    assert plan == {"refused": "Your money and limits allow 50 shares now, not 80."}
    refused = client.post(ORDERS, json=body(run_id, stop_pct=1, quantity=80))
    assert (refused.status_code, refused.json["message"]) == (400, plan["refused"])
    whole = client.post(f"{ORDERS}/plan", json=body(run_id, quantity=50)).json["data"]
    assert whole["quantity"] == 50


def test_the_strategys_limits_hold_for_an_order_placed_by_hand(client, world):  # noqa: F811
    setup = plain()
    setup["times"]["last_entry"] = "09:45"
    plan = client.post(f"{ORDERS}/plan", json=body(running(world, setup))).json["data"]
    assert plan == {"refused": "It is outside your times for new trades."}


@pytest.mark.parametrize(
    ("hour", "wanted"), [(9, True), (15, True), (12, False)], ids=["before", "after", "open"]
)
def test_nothing_is_placed_while_the_market_is_closed(world, hour, wanted):
    run_id = running(world)
    minute = 14 if hour == 9 else 30
    now = world.now.replace(hour=hour, minute=minute)
    plan = by_hand.plan(USER, by_hand.Order(run_id, "SBIN", Side.BUY), now)
    assert (plan["refused"] == "The market is closed.") is wanted


def test_a_strategy_that_is_not_running_takes_no_order(client, world):  # noqa: F811
    run_id = running(world)
    client.post(ORDERS, json=body(run_id, stop_pct=1, quantity=10))
    client.post(f"/trade-desk/api/runs/{run_id}/stop")
    plan = client.post(f"{ORDERS}/plan", json=body(run_id)).json["data"]
    assert plan == {"refused": "That strategy is no longer running."}
    # One asked for just before it was stopped is not placed, and the trader is told.
    world.step()
    assert world.sent() == []
    assert any("that strategy is no longer running." in line for line in words())


def test_a_trade_kept_for_days_cannot_begin_with_a_sell(client, world):  # noqa: F811
    run_id = running(world, plain("swing"), kind="swing")
    plan = client.post(f"{ORDERS}/plan", json=body(run_id, side="sell")).json["data"]
    assert plan == {"refused": "A trade kept for days can only begin with a buy."}
    assert client.post(f"{ORDERS}/plan", json=body(run_id)).json["data"]["refused"] is None


def test_a_stock_without_a_price_is_refused(client, world):  # noqa: F811
    plan = client.post(f"{ORDERS}/plan", json=body(running(world), symbol="NOPE")).json["data"]
    assert plan["refused"].startswith("No live price came for it.")


@pytest.mark.parametrize(
    "changes",
    [
        {"run_id": "1"},
        {"run_id": True},
        {"side": "BUY"},
        {"symbol": ""},
        {"stop_pct": 0},
        {"stop_pct": 51},
        {"target_pct": "2"},
        {"quantity": 1.5},
        {"quantity": True},
        {"quantity": 0},
        {"extra": 1},
    ],
)
def test_an_order_that_cannot_be_read_is_refused(client, world, changes):  # noqa: F811
    asked = {**body(running(world), stop_pct=1, quantity=10), **changes}
    for address in (ORDERS, f"{ORDERS}/plan"):
        assert client.post(address, json=asked).status_code == 400
    assert by_hand.waiting(USER, world.now.replace(tzinfo=None)) == []


@pytest.mark.parametrize("missing", ["stop_pct", "quantity"])
def test_an_order_is_placed_only_with_its_stop_loss_and_quantity(client, world, missing):  # noqa: F811
    asked = {**body(running(world), stop_pct=1, quantity=10), missing: None}
    assert client.post(ORDERS, json=asked).status_code == 400


def test_another_ask_landing_during_the_check_is_refused(world, monkeypatch):
    order = by_hand.Order(running(world), "SBIN", Side.BUY, 1, None, 10)
    real = opening.ready

    def raced(ctx, want):
        monkeypatch.setattr(opening, "ready", real)
        by_hand.ask(USER, order, world.now)
        return real(ctx, want)

    monkeypatch.setattr(opening, "ready", raced)
    with pytest.raises(SetupError, match="already on its way"):
        by_hand.ask(USER, order, world.now)
    world.step()
    assert world.sent() == [("BUY", 10)]


def test_orders_waiting_are_forgotten_after_their_time(world):
    by_hand.ask(USER, by_hand.Order(running(world), "SBIN", Side.BUY, 1, None, 10), world.now)
    at = world.now.replace(tzinfo=None)
    assert by_hand.waiting(USER, at) == ["SBIN"]
    assert by_hand.waiting(USER, at + timedelta(seconds=61)) == []
