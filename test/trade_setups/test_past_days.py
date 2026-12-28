"""A day that is over: the stocks its filters would have listed, and what each strategy made on it."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from flask import Flask
from flask.testing import FlaskClient

from blueprints.stock_trading import stock_trading_bp
from blueprints.trade_setups import trade_setups_bp
from database import stock_filter_db, trade_desk_db, trade_setups_db
from limiter import limiter
from services import history_service
from services.stock_filter import filters, nse_daily, scan
from services.stock_filter.clock import IST, month_of
from services.trade_setups import outcomes, past_candles, past_list
from services.trade_setups import request as wanted
from services.trade_setups.settings import parse_setup, starting_setup
from utils.trading_calendar import prev_trading_day

USER = "me"
LAST = date(2026, 12, 24)
NOW = datetime(2026, 12, 27, 12, tzinfo=IST)
STAMP = NOW.replace(tzinfo=None)
MODULES = (stock_filter_db, trade_setups_db, trade_desk_db)


#: Christmas, the one holiday near the days these tests ask about.
CLOSED = frozenset({date(2026, 12, 25)})


@pytest.fixture(autouse=True)
def empty_tables(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "utils.trading_calendar._calendar_entries", lambda _year: (CLOSED, frozenset())
    )
    for module in MODULES:
        module.Base.metadata.create_all(module.engine)
        for table in reversed(module.Base.metadata.sorted_tables):
            module.db_session.execute(table.delete())
        module.db_session.commit()
    past_list._note(None)
    outcomes._short.cache_clear()
    yield
    past_list._note(None)
    for module in MODULES:
        module.db_session.remove()


# --- The list of a past day ------------------------------------------------------


def share(symbol: str, **changes: Any) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "name": f"{symbol} LTD",
        "previous_close": 100.0,
        "open": 100.0,
        "close": 100.0,
        "volume": 1000,
        "traded_value": 20.0 * filters.CRORE,
        "high_52w": 200.0,
        "low_52w": 10.0,
        "market_cap": 2000.0 * filters.CRORE,
        **changes,
    }


def minutes(prices: Sequence[float], volume: int) -> list[dict[str, Any]]:
    """The day's minutes, from prices five minutes apart."""
    opens = datetime(LAST.year, LAST.month, LAST.day, 9, 15, tzinfo=IST)
    return [
        {
            "timestamp": int((opens + timedelta(minutes=5 * at + part)).timestamp()),
            **dict.fromkeys(("open", "high", "low", "close"), price),
            "volume": volume / 5,
        }
        for at, price in enumerate(prices)
        for part in range(5)
    ]


class Later:
    """Stands in for the scheduler: keeps the job until the test runs it."""

    def __init__(self) -> None:
        self.jobs: list[tuple[Any, tuple[Any, ...]]] = []
        #: The broker's candles by stock, for a test to change.
        self.rows: dict[str, list[dict[str, Any]]] = {}

    def start(self) -> Later:
        return self

    def add_job(self, job: Any, *, args: tuple[Any, ...], **_kwargs: Any) -> None:
        self.jobs.append((job, args))

    def run_next(self) -> None:
        job, args = self.jobs.pop(0)
        job(*args)


@pytest.fixture
def later(monkeypatch: pytest.MonkeyPatch) -> Later:
    """24 December as NSE and the broker have it: AAA passes at 9:30, BBB only at 10:00."""
    day = LAST
    for _ in range(32):
        stock_filter_db.save_day(
            day,
            [share("AAA"), share("BBB"), share("CCC")],
            STAMP,
            ranges={"AAA": (107, 100), "BBB": (106, 100), "CCC": (104, 100)},
        )
        day = prev_trading_day(day)
    stock_filter_db.save_day(
        LAST,
        [share("AAA", close=110.0), share("BBB", close=103.0), share("CCC")],
        STAMP,
        ranges={"AAA": (110, 106), "BBB": (106, 100), "CCC": (104, 100)},
    )
    rows = {
        "AAA": minutes([106, 106, 106, 107, 109.5, *[110] * 70], 500),
        "BBB": minutes([100] * 8 + [106] * 67, 200),
    }

    def history(symbol: str, *_args: Any, **_kwargs: Any) -> tuple[bool, dict[str, Any], int]:
        return True, {"data": rows[symbol]}, 200

    def no_file(_day: date) -> None:
        raise nse_daily.NotPublished("NSE's file is not out yet.")

    monkeypatch.setattr(history_service, "get_history", history)
    monkeypatch.setattr(nse_daily, "fetch_file", no_file)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(scan, "listed_symbols", lambda *_args: frozenset({"AAA", "BBB", "CCC"}))
    # The swing list of a past day has its own tests.
    monkeypatch.setattr(past_list, "_swing_items", lambda *_args: ([], (0, 0)))
    for module in (past_list, past_candles, wanted):
        monkeypatch.setattr(module, "now_ist", lambda: NOW)
    monkeypatch.setattr("services.trade_setups.past_test.now_ist", lambda: NOW)
    monkeypatch.setattr("blueprints.stock_trading.now_ist", lambda: NOW)
    made = Later()
    made.rows = rows
    monkeypatch.setattr("services.strategy_module.scheduler.start", made.start)
    return made


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> FlaskClient:
    monkeypatch.setattr("utils.session.is_session_valid", lambda: True)
    app = Flask(__name__)
    app.secret_key = "test"
    limiter.init_app(app)
    app.register_blueprint(stock_trading_bp)
    app.register_blueprint(trade_setups_bp)
    made = app.test_client()
    with made.session_transaction() as session:
        session["user"] = USER
    return made


DAYS = "/stock-trading/api/days"


def day_of(client: FlaskClient, day: date = LAST) -> dict[str, Any]:
    return client.get(f"{DAYS}/{day}").get_json()["data"]


def test_a_past_day_is_worked_out_from_the_prices_known_at_each_scan(client, later):
    assert day_of(client)["list"] is None
    assert client.post(f"{DAYS}/{LAST}/list").status_code == 202
    assert day_of(client)["making"]["date"] == LAST.isoformat()
    later.run_next()
    data = day_of(client)
    assert data["making"] is None
    found = data["list"]
    assert found["made_later"] is True
    assert [(row["symbol"], row["joined_at"][11:16]) for row in found["stocks"]] == [
        ("AAA", "09:30"),
        ("BBB", "10:30"),
    ]
    assert not any(row["removed"] for row in found["stocks"])
    first = found["stocks"][0]
    # The price of 9:30, not the close, which is told apart.
    assert (first["price"], first["day_close"], first["side"]) == (106, 110, "buy")
    assert first["change_pct"] == pytest.approx(6)


def test_a_past_list_says_when_an_update_would_have_taken_a_stock_off(client, later):
    later.rows["AAA"] = minutes([106] * 20 + [101] * 55, 500)
    stock_filter_db.save_day(
        LAST,
        [share("AAA", close=101.0), share("BBB", close=106.0)],
        STAMP,
        ranges={"AAA": (106, 101), "BBB": (106, 100)},
    )
    client.post(f"{DAYS}/{LAST}/list")
    later.run_next()
    found = {row["symbol"]: row for row in day_of(client)["list"]["stocks"]}
    # 11:30 is the first update after the price fell back at 10:55.
    assert (found["AAA"]["removed"], found["AAA"]["removed_at"][11:16]) == (True, "11:30")
    assert found["BBB"]["removed_at"] is None


def test_the_calendar_counts_each_days_stocks_and_leaves_closed_days_out(client, later):
    client.post(f"{DAYS}/{LAST}/list")
    later.run_next()
    days = client.get(f"{DAYS}?month=2026-12").json["data"]
    counts = {day["date"]: day["listed"] for day in days}
    assert counts["2026-12-24"] == 2
    assert counts["2026-12-23"] is None
    # Christmas, a Saturday, and a day still to come.
    assert not {"2026-12-25", "2026-12-26", "2026-12-28"} & set(counts)


def test_only_one_past_day_is_worked_out_at_a_time(client, later):
    assert client.post(f"{DAYS}/{LAST}/list").status_code == 202
    assert client.post(f"{DAYS}/2026-12-23/list").status_code == 409
    assert len(later.jobs) == 1


@pytest.mark.parametrize(
    ("day", "code"),
    [("2026-12-25", 409), ("2026-12-28", 409), ("2020-01-01", 409), ("soon", 400)],
)
def test_a_day_that_cannot_be_worked_out_is_refused(client, later, day, code):
    reply = client.post(f"{DAYS}/{day}/list")
    assert reply.status_code == code
    assert "day" in reply.json["message"]
    assert later.jobs == []


def test_a_list_that_cannot_be_made_says_why_and_can_be_asked_again(client, later, monkeypatch):
    def logged_out(_user: str) -> str:
        raise scan.ScanError("Log in to your broker first.")

    monkeypatch.setattr("services.trade_setups.past_test.scan.api_key_for", logged_out)
    client.post(f"{DAYS}/{LAST}/list")
    later.run_next()
    data = day_of(client)
    assert data["list"]["scanned_at"] is None
    assert data["making"]["problem"] == "Log in to your broker first."
    # What went wrong for one trader is not shown to another.
    assert past_list.progress_of("you") is None
    assert client.post(f"{DAYS}/{LAST}/list").status_code == 202


def test_the_list_a_scan_made_on_the_day_is_kept(client, later):
    on_the_day = datetime(2026, 12, 24, 9, 31)
    for kind in ("stock", "swing"):
        row = stock_filter_db._day_row(USER, LAST, on_the_day, kind)
        row.scanned_at = row.checked_at = row.attempted_at = on_the_day
    stock_filter_db.db_session.commit()
    client.post(f"{DAYS}/{LAST}/list")
    later.run_next()
    found = day_of(client)["list"]
    assert (found["made_later"], found["stocks"]) == (False, [])


@pytest.mark.parametrize("asked", ["", "?month=2026-13", "?month=December", "/24-12-2026"])
def test_a_day_or_month_that_cannot_be_read_is_refused(client, asked):
    assert client.get(f"{DAYS}{asked}").status_code == 400


def test_a_month_ends_on_its_own_last_day():
    assert month_of("2028-02") == (date(2028, 2, 1), date(2028, 2, 29))
    assert month_of("2026-12") == (date(2026, 12, 1), date(2026, 12, 31))


# --- What each strategy made -----------------------------------------------------


def figures(net: float, trades: int = 1) -> dict[str, Any]:
    return {
        "trades": trades,
        "wins": int(net > 0),
        "win_rate": 100.0 if net > 0 else 0.0,
        "net": net,
        "charges": 10.0,
        "profit_factor": None,
        "largest_fall": 0.0,
    }


def tested(name: str, net: float, day: date = LAST) -> dict[str, Any]:
    at = int(datetime(day.year, day.month, day.day, 10, tzinfo=IST).timestamp())
    return {
        "name": name,
        "all": figures(net),
        "days": [{"date": day.isoformat(), "trades": 1, "wins": int(net > 0), "net": net}],
        "trades": [{"symbol": "AAA", "entry_time": at, "net": net}],
    }


def finish(setups: dict[str, float], day: date = LAST, minute: int = 0, **request: Any) -> int:
    """A finished past test of some strategies, with what each made on a day."""
    config = parse_setup(starting_setup())
    asked = {"setups": [{"name": name, "config": config} for name in setups], **request}
    at = STAMP + timedelta(minutes=minute)
    test_id = trade_setups_db.begin_test(USER, asked, at)
    assert test_id is not None
    result = {
        "from": day.isoformat(),
        "to": day.isoformat(),
        "days": 1,
        "stocks": 1,
        "setups": [tested(name, net, day) for name, net in setups.items()],
    }
    if len(setups) > 1:
        result["together"] = tested("", sum(setups.values()), day)
    trade_setups_db.finish_test(test_id, "done", at, result=result)
    return test_id


def save(name: str, **changes: Any) -> int:
    config = starting_setup()
    config["quantity"].update(changes)
    setup_id = trade_setups_db.save_setup(USER, "stock", name, parse_setup(config), STAMP)
    assert setup_id is not None
    return setup_id


BASE = "/trade-setups/api"


def test_the_list_of_tests_says_what_each_found(client):
    finish({"First": 100.0, "Second": -40.0})
    (test,) = client.get(f"{BASE}/tests").json["data"]["tests"]
    short = test["summary"]
    assert [(row["name"], row["net"]) for row in short["setups"]] == [
        ("First", 100),
        ("Second", -40),
    ]
    # Together is how they would have run, so that is the figure of the test.
    assert short["all"]["net"] == 60
    assert [(day["date"], day["net"]) for day in short["by_day"]] == [("2026-12-24", 60)]


def test_a_day_shows_each_strategy_once_from_its_newest_test(client):
    finish({"First": 100.0, "Second": -40.0})
    newer = finish({"First": 70.0}, minute=5)
    finish({"First": 5.0}, day=date(2026, 12, 23), minute=10)
    rows = client.get(f"{BASE}/days/2026-12-24?kind=stock").json["data"]
    assert [(row["setup"], row["trades"][0]["net"]) for row in rows] == [
        ("First", 70),
        ("Second", -40),
    ]
    assert rows[0]["test_id"] == newer
    assert client.get(f"{BASE}/days/2026-12-24?kind=option").json["data"] == []
    assert client.get(f"{BASE}/days/then?kind=stock").status_code == 400


def test_a_strategys_record_says_when_it_was_changed_since_its_test(client):
    same, changed, never = save("First"), save("Second", risk=900), save("Third")
    finish({"First": 100.0, "Second": -40.0})
    # A replay is one day looked at closely, not a record.
    finish({"First": 1.0}, minute=5, replay=True)
    found = client.get(f"{BASE}/records?kind=stock").json["data"]
    assert (found[str(same)]["test"]["net"], found[str(same)]["test"]["changed"]) == (100, False)
    assert found[str(changed)]["test"]["changed"] is True
    assert found[str(never)] == {
        "test": None,
        "sandbox": None,
        "live": None,
        "today": {"sandbox": None, "live": None},
    }


def test_a_strategys_record_keeps_sandbox_and_live_apart(client):
    setup_id = save("First")
    for mode, gross in (("sandbox", 100.0), ("live", -50.0)):
        run_id = trade_desk_db.start_run(
            {
                "user_id": USER,
                "kind": "stock",
                "setup_id": setup_id,
                "name": "First",
                "mode": mode,
                "broker": "",
                "state": {},
                "started_at": STAMP,
            }
        )
        assert run_id is not None
        for status in ("closed", "open"):
            trade_desk_db.db_session.add(
                trade_desk_db.DeskTrade(
                    user_id=USER,
                    run_id=run_id,
                    mode=mode,
                    symbol="AAA",
                    exchange="NSE",
                    signal_symbol="AAA",
                    signal_exchange="NSE",
                    side="buy",
                    action="BUY",
                    product="MIS",
                    status=status,
                    quantity=10,
                    held=0,
                    gross=gross,
                    charges=10.0,
                    config={},
                    state={},
                    note="",
                    created_at=STAMP,
                    opened_at=STAMP,
                    closed_at=STAMP if status == "closed" else None,
                )
            )
        trade_desk_db.db_session.commit()
    row = client.get(f"{BASE}/records?kind=stock").json["data"][str(setup_id)]
    # Only the closed trade of each counts.
    assert row["sandbox"] == {"trades": 1, "wins": 1, "net": 90, "charges": 10, "days": 1}
    assert row["live"] == {"trades": 1, "wins": 0, "net": -60, "charges": 10, "days": 1}
    assert sorted(row["running"]) == ["live", "sandbox"]
