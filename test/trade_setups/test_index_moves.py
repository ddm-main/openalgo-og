"""How the indexes the option strategies follow moved, on the Option Days page."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pytest
from flask import Flask
from flask.testing import FlaskClient

from blueprints.trade_setups import trade_setups_bp
from database import trade_setups_db as store
from limiter import limiter
from services import history_service
from services.stock_filter import scan
from services.stock_filter.clock import IST
from services.trade_desk import market
from services.trade_desk.market import Price
from services.trade_setups import past_candles
from services.trade_setups.settings import parse_setup, starting_setup

USER = "me"
#: A Thursday, during the session; the Friday after it is Christmas.
NOW = datetime(2026, 12, 24, 11, 0, tzinfo=IST)
BASE = "/trade-setups/api"


@pytest.fixture(autouse=True)
def empty_tables(monkeypatch: pytest.MonkeyPatch):
    closed = frozenset({date(2026, 12, 25)})
    monkeypatch.setattr(
        "utils.trading_calendar._calendar_entries", lambda _year: (closed, frozenset())
    )
    store.Base.metadata.create_all(store.engine)
    for table in reversed(store.Base.metadata.sorted_tables):
        store.db_session.execute(table.delete())
    store.db_session.commit()
    yield
    store.db_session.remove()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> FlaskClient:
    monkeypatch.setattr("utils.session.is_session_valid", lambda: True)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    set_clock(monkeypatch, NOW)
    config = starting_setup("average_cross", "option")
    config["option"]["index"] = "BANKNIFTY"
    saved = store.save_setup(
        USER, "option", "Mine", parse_setup(config, "option"), NOW.replace(tzinfo=None)
    )
    assert saved is not None
    app = Flask(__name__)
    app.secret_key = "test"
    limiter.init_app(app)
    app.register_blueprint(trade_setups_bp)
    made = app.test_client()
    with made.session_transaction() as session:
        session["user"] = USER
    return made


def set_clock(monkeypatch: pytest.MonkeyPatch, now: datetime) -> None:
    monkeypatch.setattr("blueprints.trade_setups.now_ist", lambda: now)
    monkeypatch.setattr(past_candles, "now_ist", lambda: now)


def daily(**closes: float) -> list[dict[str, Any]]:
    """Daily candles by day of December, as a broker sends them."""
    return [
        {
            "timestamp": int(datetime(2026, 12, int(day[1:]), tzinfo=IST).timestamp()),
            "open": close,
            "high": close + 50,
            "low": close - 50,
            "close": close,
            "volume": 0,
        }
        for day, close in closes.items()
    ]


def test_today_shows_the_price_now(client: FlaskClient, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[Any] = []

    def prices(wanted: list[tuple[str, str]], _key: str) -> dict[tuple[str, str], Price]:
        asked.extend(wanted)
        return {("BANKNIFTY", "NSE_INDEX"): Price(52_000.0, None, None, 51_500.0)}

    monkeypatch.setattr(market, "prices", prices)
    data = client.get(f"{BASE}/indexes/2026-12-24").get_json()["data"]
    assert asked == [("BANKNIFTY", "NSE_INDEX")]
    assert data == {
        "indexes": [
            {
                "index": "BANKNIFTY",
                "close": 52_000.0,
                "previous_close": 51_500.0,
                "high": None,
                "low": None,
            }
        ],
        "problem": None,
    }


def test_today_without_a_price_shows_none(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(market, "prices", lambda _wanted, _key: {})
    (row,) = client.get(f"{BASE}/indexes/2026-12-24").get_json()["data"]["indexes"]
    assert (row["index"], row["close"], row["previous_close"]) == ("BANKNIFTY", None, None)


def test_a_past_day_is_read_from_its_daily_candle(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = daily(d21=51_000, d22=51_400, d23=51_100)
    monkeypatch.setattr(
        history_service, "get_history", lambda *_args, **_kwargs: (True, {"data": rows}, 200)
    )
    (row,) = client.get(f"{BASE}/indexes/2026-12-23").get_json()["data"]["indexes"]
    assert row == {
        "index": "BANKNIFTY",
        "close": 51_100.0,
        "previous_close": 51_400.0,
        "high": 51_150.0,
        "low": 51_050.0,
    }


def test_a_day_the_broker_has_no_candle_for_does_not_show_the_day_before(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = daily(d21=51_000, d22=51_400)
    monkeypatch.setattr(
        history_service, "get_history", lambda *_args, **_kwargs: (True, {"data": rows}, 200)
    )
    (row,) = client.get(f"{BASE}/indexes/2026-12-23").get_json()["data"]["indexes"]
    assert row["close"] is None


def test_without_a_broker_login_the_page_says_why(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def signed_out(_user: str) -> str:
        raise scan.ScanError("Log in to your broker first.")

    monkeypatch.setattr(scan, "api_key_for", signed_out)
    data = client.get(f"{BASE}/indexes/2026-12-23").get_json()["data"]
    assert data["problem"] == "Log in to your broker first."
    assert [row["close"] for row in data["indexes"]] == [None]


@pytest.mark.parametrize(
    ("day", "said"),
    [
        ("2026-12-28", "Choose today or a day before it."),
        ("24-12-2026", "Choose the day again. It could not be read."),
    ],
)
def test_a_day_that_is_not_over_or_not_a_day_is_refused(
    client: FlaskClient, day: str, said: str
) -> None:
    reply = client.get(f"{BASE}/indexes/{day}")
    assert (reply.status_code, reply.get_json()["message"]) == (400, said)


def test_the_last_trading_day_leaves_out_weekends_and_holidays(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.get(f"{BASE}/today").get_json()["data"] == {
        "today": "2026-12-24",
        "trading_day": True,
        "last_trading_day": "2026-12-23",
    }
    set_clock(monkeypatch, NOW + timedelta(days=3))
    assert client.get(f"{BASE}/today").get_json()["data"] == {
        "today": "2026-12-27",
        "trading_day": False,
        "last_trading_day": "2026-12-24",
    }
