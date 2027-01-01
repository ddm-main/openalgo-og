"""Ready for the market: what is missing, and the morning reminder to log in."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pytest
from desk_world import USER, World, plain, start
from test_routes import client  # noqa: F401 - `client` is a fixture

from database import stock_filter_db
from database import trade_desk_db as store
from services.stock_filter import scan
from services.stock_filter.clock import IST
from services.trade_desk import ai_check, readiness, schedule

STOCKS = ("stock", "swing")
NIFTY = ("NIFTY", "NSE_INDEX")


class Morning:
    """A trader's broker login, stock list and AI models."""

    def __init__(self) -> None:
        self.session: tuple[Any, ...] = ("token", "kotak", "ME1", None)
        self.login_is_todays = True
        self.daily = True
        self.listed: dict[str, Any] | None = {"problem": None, "stocks": [{"removed": False}] * 3}


@pytest.fixture
def morning(world: World, monkeypatch: pytest.MonkeyPatch) -> Morning:
    made = Morning()
    world.price(24_000, NIFTY)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(scan, "settings_for", lambda _user: (None, made.daily))
    monkeypatch.setattr(stock_filter_db, "get_list", lambda _user, _day: made.listed)
    monkeypatch.setattr(readiness, "resolve_session", lambda _key: made.session)
    monkeypatch.setattr(
        readiness, "token_still_current", lambda _user, _broker: made.login_is_todays
    )
    return made


def missing(world: World, kinds: tuple[str, ...] = STOCKS) -> list[str]:
    closed, parts = readiness.look(USER, kinds, world.now)
    assert closed is None
    assert parts
    return [part.name for part in parts if not part.ok]


def test_all_is_ready(world: World, morning: Morning) -> None:
    start(world, plain())
    _closed, parts = readiness.look(USER, STOCKS, world.now)
    assert [(part.name, part.words) for part in parts] == [
        ("broker", "Logged in today."),
        ("prices", "NIFTY is at 24,000.00."),
        ("stocks", "3 on today's list."),
        ("strategies", "1 running."),
    ]
    assert missing(world) == []
    assert missing(world, ("option",)) == ["strategies"]


def test_each_missing_part_is_named(world: World, morning: Morning) -> None:
    assert missing(world) == ["strategies"]
    del world.prices[NIFTY]
    morning.daily = False
    assert missing(world) == ["prices", "stocks", "strategies"]
    morning.daily, morning.listed = True, {"problem": "NSE did not answer.", "stocks": []}
    assert missing(world) == ["prices", "stocks", "strategies"]


@pytest.mark.parametrize("way", ["yesterday", "refused", "nobody"])
def test_only_todays_login_counts(world: World, morning: Morning, way: str) -> None:
    start(world, plain())
    if way == "yesterday":
        morning.login_is_todays = False
    elif way == "refused":
        morning.session = (None, None, None, "Log in.")
    else:
        morning.session = (None, None, None, None)
    assert missing(world) == ["broker"]


def test_the_ai_counts_only_while_it_is_on(
    world: World, morning: Morning, monkeypatch: pytest.MonkeyPatch
) -> None:
    start(world, plain())
    monkeypatch.setattr(ai_check, "can_ask", lambda needed: needed < 2)
    for changes, lacks in (
        ({}, []),
        ({"ai_check": True}, []),
        ({"ai_check": True, "ai_two": True}, ["ai"]),
    ):
        store.save_settings(USER, {**store.get_settings(USER), **changes})
        assert missing(world) == lacks


def test_a_closed_market_says_when_it_opens(world: World, morning: Morning) -> None:
    holiday = datetime(2026, 12, 26, 10, 0, tzinfo=IST)
    assert readiness.look(USER, STOCKS, holiday) == (
        "The market is closed today. It opens on Monday 28 December.",
        [],
    )
    evening = world.now.replace(hour=15, minute=30)
    assert (readiness.look(USER, STOCKS, evening)[0] or "").startswith("The market has closed.")


def test_the_page_reads_it(client, world, morning):  # noqa: F811
    reply = client.get("/trade-desk/api/ready?kinds=stock,swing").json["data"]
    assert reply["closed"] is None
    assert reply["parts"][0] == {
        "name": "broker",
        "label": "Broker",
        "ok": True,
        "words": "Logged in today.",
    }
    assert client.get("/trade-desk/api/ready?kinds=nothing").status_code == 400


# --- The reminder -------------------------------------------------------------------


@pytest.fixture
def reminded(world: World, morning: Morning, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    sent: list[str] = []
    monkeypatch.setattr(readiness.bus, "publish", lambda event: sent.append(event.text))
    monkeypatch.setattr(schedule, "now_ist", lambda: world.now)
    morning.login_is_todays = False
    return sent


def at(world: World, hour: int, minute: int, day: date | None = None) -> None:
    world.now = world.now.replace(hour=hour, minute=minute)
    if day is not None:
        world.now = world.now.replace(month=day.month, day=day.day)
    schedule.login_reminder_tick()


def test_it_comes_once_a_day_from_nine(world: World, reminded: list[str]) -> None:
    start(world, plain())
    at(world, 8, 59)
    assert reminded == []
    at(world, 9, 0)
    at(world, 9, 1)
    assert reminded == [readiness.REMINDER]
    assert [event["text"] for event in store.list_events(USER)] == [readiness.REMINDER]
    at(world, 9, 0, date(2026, 12, 26))
    assert len(reminded) == 1
    at(world, 9, 0, date(2026, 12, 28))
    assert len(reminded) == 2


def test_it_is_not_sent_without_need(world: World, morning: Morning, reminded: list[str]) -> None:
    at(world, 9, 0)
    start(world, plain())
    morning.login_is_todays = True
    at(world, 9, 1)
    morning.login_is_todays = False
    at(world, 15, 30)
    assert reminded == []
