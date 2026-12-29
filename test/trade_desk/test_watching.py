"""A stock's chart as a strategy sees it, and why the strategy's own trades went as they did."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from desk_world import SBIN, World, plain, start, trades
from test_routes import client, opened, saved  # noqa: F401 - `client` is a fixture

from database import stock_filter_db
from database import trade_desk_db as store
from services import history_service
from services.risk import Side
from services.stock_filter import scan
from services.trade_desk import schedule, watching
from services.trade_setups import past_candles

CHARTS, STUDIES = "/trade-desk/api/charts", "/trade-desk/api/studies"


def rows(world: World, closes: list[float]) -> list[dict[str, float]]:
    """Five-minute candles of the day and the one before, the last closed just before now."""
    size = 300
    last = int(world.now.timestamp()) // size * size - size
    return [
        {
            "timestamp": last - size * (len(closes) - 1 - at),
            "open": price,
            "high": price + 0.1,
            "low": price - 0.1,
            "close": price,
            "volume": 100,
        }
        for at, price in enumerate(closes)
    ]


@pytest.fixture
def prices(world: World, monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The closes the broker answers with; a test may change them."""
    closes = [100.0] * 6
    monkeypatch.setattr(
        watching, "today_candles", lambda *_: past_candles.clean(rows(world, closes), 5)
    )
    return closes


def test_a_chart_shows_the_candles_the_lines_and_the_rules(client, world, prices):  # noqa: F811
    setup_id = saved(world)
    reply = client.get(f"{CHARTS}/{setup_id}?symbol=SBIN")
    data = reply.json["data"]
    assert reply.status_code == 200
    assert (data["symbol"], data["strategy"], data["minutes"]) == ("SBIN", "Mine", 5)
    assert data["candles"]["close"] == prices
    assert {len(line["values"]) for line in data["lines"]} == {len(prices)}
    assert data["conditions"][0]["starts"] is True
    assert (data["listed_for"], data["running"], data["trades"]) == ("both", [], [])


def test_a_chart_holds_every_loaded_day_and_opens_on_the_last_two(
    client,  # noqa: F811
    world,
    monkeypatch,
):
    today = rows(world, [100.0] * 6)
    earlier = [
        {**row, "timestamp": row["timestamp"] - 86_400 * days}
        for days in (3, 2, 1)
        for row in today
    ]
    monkeypatch.setattr(
        watching, "today_candles", lambda *_: past_candles.clean(earlier + today, 5)
    )
    data = client.get(f"{CHARTS}/{saved(world)}?symbol=SBIN").json["data"]
    times = data["candles"]["time"]
    assert (len(times), len(data["lines"][0]["values"])) == (24, 24)
    # The day before is in view, and only the day's own signals are told.
    assert (times.index(data["view_from"]), times.index(data["day_starts"])) == (12, 18)


def test_a_running_strategys_trade_is_on_its_chart(client, world, prices):  # noqa: F811
    opened(world)
    (setup_id,) = {run["setup_id"] for run in store.list_runs("me")} or {0}
    data = client.get(f"{CHARTS}/{setup_id}?symbol=SBIN").json["data"]
    assert data["running"] == ["sandbox"]
    (trade,) = data["trades"]
    assert (trade["symbol"], trade["action"], trade["closed_at"]) == ("SBIN", "BUY", None)
    other = client.get(f"{CHARTS}/{setup_id}?symbol=INFY").json["data"]
    assert other["trades"] == []


@pytest.mark.parametrize(
    ("asked", "status"),
    [
        ("symbol=SBIN&day=then", 400),
        ("symbol=", 400),
        ("", 400),
        (f"symbol={'A' * 31}", 400),
        ("symbol=SBIN&day=2999-01-01", 400),
    ],
)
def test_a_chart_that_cannot_be_shown_is_refused(client, world, prices, asked, status):  # noqa: F811
    assert client.get(f"{CHARTS}/{saved(world)}?{asked}").status_code == status


def test_a_chart_of_a_strategy_that_is_gone_or_without_prices_says_so(
    client,  # noqa: F811
    world,
    monkeypatch,
):
    gone = client.get(f"{CHARTS}/999?symbol=SBIN")
    assert (gone.status_code, "no longer saved" in gone.json["message"]) == (400, True)
    setup_id = saved(world)
    monkeypatch.setattr(watching, "today_candles", lambda *_: None)
    empty = client.get(f"{CHARTS}/{setup_id}?symbol=SBIN")
    assert (empty.status_code, "sent no prices for SBIN" in empty.json["message"]) == (400, True)

    def not_logged_in(*_: object) -> None:
        raise past_candles.CandlesUnavailable("Log in to your broker.")

    monkeypatch.setattr(watching, "today_candles", not_logged_in)
    out = client.get(f"{CHARTS}/{setup_id}?symbol=SBIN")
    assert (out.status_code, out.json["message"]) == (409, "Log in to your broker.")


def test_a_closed_trade_is_studied_by_the_stop_loss_it_began_with(
    client,  # noqa: F811
    world,
    prices,
    monkeypatch,
):
    # The broker has no prices for the day before, so its signals are left untold.
    monkeypatch.setattr(past_candles, "load", lambda *_: None)
    run_id = start(world, plain())
    world.signal(run_id, Side.BUY, 100)
    world.step()
    world.step()
    world.price(98.9)
    world.step()
    world.step()
    (row,) = trades()
    assert row["status"] == "closed"
    setup_id = store.runs_of("me")[run_id][1]
    today = world.now.date()
    data = client.get(f"{STUDIES}/{setup_id}?mode=sandbox&day={today}").json["data"]
    (trade,) = data["trades"]
    assert (trade["symbol"], trade["index"], trade["side"]) == ("SBIN", "SBIN", "buy")
    assert trade["stop"] == row["first_stop"]
    assert trade["exits"][0]["reason"] == "stop"
    assert trade["net"] < 0
    assert data["lessons"] == [{"lesson": trade["lesson"], "trades": 1, "net": trade["net"]}]
    # Chosen stocks can have their signals told; every day at once cannot.
    assert data["untraded"] == []
    whole = client.get(f"{STUDIES}/{setup_id}?mode=sandbox").json["data"]
    assert (len(whole["trades"]), whole["untraded"]) == (1, None)
    # The other mode, and the day before, have none of it.
    assert client.get(f"{STUDIES}/{setup_id}?mode=live").json["data"]["trades"] == []
    before = today - timedelta(days=1)
    earlier = client.get(f"{STUDIES}/{setup_id}?mode=sandbox&day={before}").json["data"]
    assert earlier["trades"] == []


@pytest.mark.parametrize("asked", ["", "mode=paper", "mode=live&day=x", "mode=live&day=2999-01-01"])
def test_a_study_that_cannot_be_read_is_refused(client, world, asked):  # noqa: F811
    assert client.get(f"{STUDIES}/{saved(world)}?{asked}").status_code == 400


def test_the_desk_tells_only_what_happened_today(client, world):  # noqa: F811
    at = world.now.replace(tzinfo=None)
    for text, when in (("Yesterday.", at - timedelta(days=1)), ("Today.", at)):
        store.add_event("me", None, "info", text, when)
    events = client.get("/trade-desk/api/desk?kinds=stock").json["data"]["events"]
    assert [event["text"] for event in events] == ["Today."]


def test_the_newest_candles_are_looked_at_without_asking_for_them(world):
    from desk_world import Feed

    feed = Feed(world)
    assert feed.newest.look(SBIN, 5, int(world.now.timestamp())) is None
    # Looking alone never subscribes a stock.
    assert feed.heard == set()


@pytest.fixture
def asked(world: World, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """The evening of the day, with a strategy running and a broker that notes what it is asked."""
    found: list[tuple[str, str]] = []
    stock_filter_db.Base.metadata.create_all(stock_filter_db.engine)

    def get_history(symbol, _exchange, _interval, first, last, **_more):
        found.append((symbol, last))
        days = [date.fromisoformat(first), date.fromisoformat(last)]
        size = 86_400
        data = [
            {**row, "timestamp": row["timestamp"] - size * back}
            for back in range((world.now.date() - days[0]).days + 1)
            for row in rows(world, [100.0] * 6)
            if days[0] <= world.now.date() - timedelta(days=back) <= days[1]
        ]
        return True, {"data": data}, 200

    monkeypatch.setattr(history_service, "get_history", get_history)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(schedule, "_prepared", {})
    start(world, {**plain(), "entry": {**plain()["entry"], "stocks": "chosen", "symbols": "SBIN"}})
    return found


def _evening(world: World, monkeypatch: pytest.MonkeyPatch, minute: int) -> None:
    now = world.now.replace(hour=16, minute=minute)
    monkeypatch.setattr(schedule, "now_ist", lambda: now)


def test_the_days_prices_are_asked_for_once_after_the_close(world, asked, monkeypatch):
    _evening(world, monkeypatch, 5)
    schedule.prepare_results_tick()
    assert ("SBIN", world.now.date().isoformat()) in asked
    assert schedule._prepared == {"me": world.now.date()}
    count = len(asked)
    # A later look, after a restart too, reads what was saved.
    monkeypatch.setattr(schedule, "_prepared", {})
    monkeypatch.setattr(watching, "_today", type(watching._today)(maxsize=64, ttl=90))
    _evening(world, monkeypatch, 50)
    schedule.prepare_results_tick()
    assert schedule._prepared == {"me": world.now.date()}
    assert len(asked) == count


def test_results_are_not_got_ready_before_the_day_is_over(world, asked, monkeypatch):
    _evening(world, monkeypatch, 4)
    schedule.prepare_results_tick()
    assert asked == []


def test_results_wait_for_a_broker_that_is_logged_out(world, asked, monkeypatch):
    _evening(world, monkeypatch, 5)
    with monkeypatch.context() as away:
        away.setattr(
            history_service, "get_history", lambda *_a, **_k: (False, {"message": "log in"}, 403)
        )
        schedule.prepare_results_tick()
    schedule.prepare_results_tick()
    assert asked != []
