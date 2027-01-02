"""What the Run Strategies pages can ask for, and what it is refused."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from desk_world import USER, World, plain, start, trades
from flask import Flask
from flask.testing import FlaskClient

from blueprints.trade_desk import trade_desk_bp
from database import trade_desk_db as store
from database import trade_setups_db
from limiter import limiter
from services.risk import Side
from services.trade_desk import checks, settings
from services.trade_setups.settings import parse_setup


@pytest.fixture
def client(world: World, monkeypatch: pytest.MonkeyPatch) -> FlaskClient:
    app = Flask(__name__)
    app.secret_key = "test"
    limiter.init_app(app)
    app.register_blueprint(trade_desk_bp)
    monkeypatch.setattr("utils.session.is_session_valid", lambda: True)
    monkeypatch.setattr("blueprints.trade_desk.now_ist", lambda: world.now)
    monkeypatch.setattr("services.stock_filter.scan.api_key_for", lambda _user: "key")
    monkeypatch.setattr(checks, "run_checks", lambda _asked: [checks.Check("Broker", True, "ok")])
    made = app.test_client()
    with made.session_transaction() as session:
        session["user"], session["logged_in"] = USER, True
    return made


def saved(world: World, setup: dict[str, Any] | None = None, name: str = "Mine") -> int:
    at = world.now.replace(tzinfo=None)
    setup_id = trade_setups_db.save_setup(USER, "stock", name, parse_setup(setup or plain()), at)
    assert setup_id is not None
    return setup_id


def opened(world: World) -> int:
    run_id = start(world, plain())
    world.signal(run_id, Side.BUY, 100)
    world.step()
    world.step()
    return int(trades()[0]["id"])


def test_a_setup_starts_once_and_is_shown(client, world):
    body = {"setup_id": saved(world), "mode": "sandbox"}
    assert client.post("/trade-desk/api/runs", json=body).status_code == 200
    again = client.post("/trade-desk/api/runs", json=body)
    assert (again.status_code, again.json["message"]) == (409, "This strategy is already running.")
    data = client.get("/trade-desk/api/desk?kinds=stock,swing").json["data"]
    assert [(run["name"], run["mode"], run["status"]) for run in data["runs"]] == [
        ("Mine", "sandbox", "on")
    ]
    assert client.get("/trade-desk/api/desk?kinds=option").json["data"]["runs"] == []


def test_a_hidden_setup_is_marked(client, world):
    kept, hidden = saved(world), saved(world, name="Hidden")
    trade_setups_db.set_hidden(USER, hidden, hidden=True)
    setups = client.get("/trade-desk/api/desk?kinds=stock").json["data"]["setups"]
    assert [(each["id"], each["hidden"]) for each in setups] == [(kept, False), (hidden, True)]


@pytest.mark.parametrize(
    ("note", "blocked"), [("Not trading: Log in first.", True), ("No fresh candles for 1.", False)]
)
def test_the_page_is_told_when_something_keeps_a_run_from_trading(client, world, note, blocked):
    client.post("/trade-desk/api/runs", json={"setup_id": saved(world), "mode": "sandbox"})
    store.change_run(store.list_runs(USER)[0]["id"], note=note, day=world.now.date())
    (run,) = client.get("/trade-desk/api/desk?kinds=stock").json["data"]["runs"]
    assert (run["note"], run["blocked"]) == (note, blocked)


@pytest.mark.parametrize("later", [timedelta(hours=8), timedelta(days=2)])
def test_what_was_said_of_the_candles_ends_with_the_market_day(client, world, later):
    client.post("/trade-desk/api/runs", json={"setup_id": saved(world), "mode": "sandbox"})
    run_id = store.list_runs(USER)[0]["id"]
    day, world.now = world.now.date(), world.now + later
    for note, shown in [("No fresh candles for 1.", ""), ("Not trading: Log in first.",) * 2]:
        store.change_run(run_id, note=note, day=day)
        (run,) = client.get("/trade-desk/api/desk?kinds=stock").json["data"]["runs"]
        assert run["note"] == shown


def test_a_setup_that_is_not_ready_does_not_start(client, world, monkeypatch):
    monkeypatch.setattr(
        checks, "run_checks", lambda _asked: [checks.Check("Broker", False, "Log in first.")]
    )
    reply = client.post("/trade-desk/api/runs", json={"setup_id": saved(world), "mode": "live"})
    assert (reply.status_code, reply.json["message"]) == (409, "Broker: Log in first.")
    assert store.list_runs(USER) == []


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"setup_id": 1},
        {"setup_id": True, "mode": "sandbox"},
        {"setup_id": "1", "mode": "sandbox"},
        {"setup_id": 1, "mode": "paper"},
        {"setup_id": 999, "mode": "sandbox"},
    ],
)
def test_a_start_that_cannot_be_read_is_refused(client, body):
    assert client.post("/trade-desk/api/runs", json=body).status_code == 400


def test_starting_again_the_same_day_keeps_the_days_counts(client, world):
    setup = plain()
    setup["limits"]["stops"].update(on=True, count=1)
    body = {"setup_id": saved(world, setup), "mode": "sandbox"}
    run_id = client.post("/trade-desk/api/runs", json=body).json["data"]["id"]
    world.signal(run_id, Side.BUY, 100)
    world.step()
    world.step()
    world.price(98)
    world.step()
    world.step()
    assert client.post(f"/trade-desk/api/runs/{run_id}/stop").status_code == 200
    world.step()
    again = client.post("/trade-desk/api/runs", json=body).json["data"]["id"]
    assert again != run_id
    world.price(100)
    world.signal(again, Side.BUY, 100)
    world.step()
    assert len(trades()) == 1
    (run,) = client.get("/trade-desk/api/desk?kinds=stock").json["data"]["runs"]
    assert run["ended"] == "stops"


@pytest.mark.parametrize(("clock", "over"), [("15:29", False), ("15:30", True)])
def test_the_page_is_told_when_the_market_has_closed(client, world, clock, over):
    hour, minute = map(int, clock.split(":"))
    world.now = world.now.replace(hour=hour, minute=minute, second=0)
    assert client.get("/trade-desk/api/desk?kinds=stock").json["data"]["over"] is over


def test_an_open_trade_is_shown_with_its_money(client, world):
    opened(world)
    world.price(101)
    world.step()
    (trade,) = client.get("/trade-desk/api/desk?kinds=stock").json["data"]["open"]
    assert (trade["held"], trade["money"], trade["target"]) == (100, 99.0, 102)


def test_a_trade_is_closed_only_by_its_owner_and_only_while_open(client, world):
    trade_id = opened(world)
    assert client.post("/trade-desk/api/trades/9999/close").status_code == 409
    store.change_trade(trade_id, user_id="someone else")
    assert client.post(f"/trade-desk/api/trades/{trade_id}/close").status_code == 409
    store.change_trade(trade_id, user_id=USER)
    assert client.post(f"/trade-desk/api/trades/{trade_id}/close").status_code == 200
    world.step()
    world.step()
    assert client.post(f"/trade-desk/api/trades/{trade_id}/close").status_code == 409


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"stop": 99.5, "target": None}, 200),
        ({"stop": 100.5, "target": None}, 400),
        ({"stop": None, "target": 99}, 400),
        ({"stop": None, "target": None}, 400),
        ({"stop": True, "target": None}, 400),
        ({"stop": "99", "target": None}, 400),
        ({"stop": 0, "target": None}, 400),
        ({"stop": 99}, 400),
    ],
)
def test_changing_a_stop_or_target(client, world, body, code):
    trade_id = opened(world)
    reply = client.post(f"/trade-desk/api/trades/{trade_id}/levels", json=body)
    assert reply.status_code == code


def test_an_answer_is_taken_only_for_a_trade_that_asks(client, world):
    trade_id = opened(world)
    address = f"/trade-desk/api/trades/{trade_id}/answer"
    assert client.post(address, json={"held": True}).status_code == 409
    store.change_trade(trade_id, status="check")
    assert client.post(address, json={"held": 1}).status_code == 400
    assert client.post(address, json={"held": False}).status_code == 200
    world.step()
    assert trades()[0]["status"] == "closed"


@pytest.mark.parametrize(
    "change", [{"live_stock": 1}, {"total_loss": 0}, {"total_loss": "9"}, {"extra": 1}]
)
def test_settings_that_make_no_sense_are_refused(client, change):
    reply = client.put("/trade-desk/api/settings", json={**settings.START, **change})
    assert reply.status_code == 400
    assert client.put("/trade-desk/api/settings", json=settings.START).status_code == 200


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"stop_pct": 2}, 200),
        ({"stop_pct": 51}, 400),
        ({"quantity": 1.5}, 400),
        ({"quantity": 0}, 400),
        ({"symbol": "", "quantity": 1}, 400),
    ],
)
def test_a_stocks_own_values(client, world, change, code):
    body = {"symbol": "sbin", "stop_pct": None, "target_pct": None, "quantity": None, **change}
    assert client.put("/trade-desk/api/overrides", json=body).status_code == code
    kept = store.get_overrides(USER, world.now.date())
    assert list(kept) == (["SBIN"] if code == 200 else [])
    if code == 200:
        body.update(stop_pct=None)
        client.put("/trade-desk/api/overrides", json=body)
        assert store.get_overrides(USER, world.now.date()) == {}


def closed_at(world: World, price: float) -> int:
    """A trade of 100 bought at 100 and closed at a price, on the world's day."""
    world.price(100)
    opened(world)
    trade_id = int(trades()[-1]["id"])
    world.price(price)
    world.step()
    store.ask_change(USER, trade_id, close_asked=True)
    world.step()
    world.step()
    return trade_id


def test_a_past_day_shows_its_trades_with_how_each_left(client, world):
    closed_at(world, 101)
    (trade,) = client.get("/trade-desk/api/days/2026-12-24?kinds=stock").json["data"]
    assert (trade["setup"], trade["status"], trade["entry_price"]) == ("Setup 1", "closed", 100)
    # 100 shares bought at 100 and sold at 101, less the 2 of charges a test pays.
    assert (trade["exit_price"], trade["money"], trade["charges"]) == (101, 98, 2)
    assert client.get("/trade-desk/api/days/2026-12-24?kinds=option").json["data"] == []
    assert client.get("/trade-desk/api/days/2026-12-23?kinds=stock").json["data"] == []


def test_an_open_trade_has_no_exit_price(client, world):
    opened(world)
    (trade,) = client.get("/trade-desk/api/days/2026-12-24?kinds=stock").json["data"]
    assert (trade["status"], trade["exit_price"]) == ("open", None)


def test_a_month_adds_up_each_day_and_keeps_live_apart(client, world):
    first, second = closed_at(world, 101), closed_at(world, 99)
    days = client.get("/trade-desk/api/days?kinds=stock&month=2026-12").json["data"]
    assert days == [{"date": "2026-12-24", "mode": "sandbox", "trades": 2, "wins": 1, "net": -4}]
    store.change_trade(second, mode="live")
    days = client.get("/trade-desk/api/days?kinds=stock&month=2026-12").json["data"]
    assert [(day["mode"], day["net"]) for day in days] == [("live", -102), ("sandbox", 98)]
    assert client.get("/trade-desk/api/days?kinds=stock&month=2026-11").json["data"] == []
    # Another trader's day is not this one's.
    store.change_trade(first, user_id="you")
    days = client.get("/trade-desk/api/days?kinds=stock&month=2026-12").json["data"]
    assert [day["mode"] for day in days] == ["live"]


@pytest.mark.parametrize(
    "asked",
    [
        "days?kinds=stock",
        "days?kinds=stock&month=2026-13",
        "days?kinds=stock&month=December",
        "days?month=2026-12",
        "days/2026-12-24",
        "days/2026-12-24?kinds=shares",
        "days/yesterday?kinds=stock",
        "desk?kinds=stock,shares",
    ],
)
def test_a_day_that_cannot_be_read_is_refused(client, asked):
    assert client.get(f"/trade-desk/api/{asked}").status_code == 400
