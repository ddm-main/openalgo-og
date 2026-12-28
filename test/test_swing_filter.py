"""The swing list: its own filters, how it is made from closing figures, and who uses it."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pytest
from flask import Flask
from flask.testing import FlaskClient

from blueprints.stock_trading import stock_trading_bp
from database import stock_filter_db as store
from database import trade_desk_db, trade_setups_db
from limiter import limiter
from services import history_service
from services.stock_filter import filters, nse_daily, scan, schedule, swing, together
from services.stock_filter.clock import IST
from services.trade_desk import checks, signals
from services.trade_setups import past_candles, past_list, past_test
from services.trade_setups import request as wanted
from services.trade_setups.settings import parse_setup, starting_setup
from utils.trading_calendar import prev_trading_day

USER = "me"
#: Thursday. Friday the 25th is a holiday, so the next session is Monday the 28th.
CLOSED = date(2026, 12, 24)
MONDAY = date(2026, 12, 28)
MORNING = datetime(2026, 12, 28, 9, 0, tzinfo=IST)
WEEKEND = datetime(2026, 12, 27, 12, tzinfo=IST)
CRORE = filters.CRORE


@pytest.fixture(autouse=True)
def clean(monkeypatch: pytest.MonkeyPatch):
    holiday = frozenset({date(2026, 12, 25)})
    monkeypatch.setattr(
        "utils.trading_calendar._calendar_entries", lambda _year: (holiday, frozenset())
    )
    for module in (store, trade_setups_db, trade_desk_db):
        module.Base.metadata.create_all(module.engine)
        for table in reversed(module.Base.metadata.sorted_tables):
            module.db_session.execute(table.delete())
        module.db_session.commit()
    monkeypatch.setattr(schedule, "_last_load", None)
    monkeypatch.setattr(schedule.keep_awake, "hold", lambda _wanted: None)
    monkeypatch.setattr(scan, "listed_symbols", lambda *_args: frozenset({"UP", "TOP", "OLD"}))
    past_list._note(None)
    yield
    past_list._note(None)
    for module in (store, trade_setups_db, trade_desk_db):
        module.db_session.remove()


def config(**changes: dict[str, Any]) -> filters.FilterConfig:
    """Only the trend and the averages, so a test names what else it is about."""
    raw = filters.default_config("swing").to_dict()
    for key in ("year_range", "traded_value", "market_cap"):
        raw["filters"][key]["on"] = False
    raw["filters"]["moving_average"]["days"] = 20
    for key, value in changes.items():
        raw["filters"][key].update(value)
    return filters.parse_config(raw, "swing")


def share(symbol: str, close: float, previous: float | None = None, **more: Any) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "name": f"{symbol} LTD",
        "previous_close": close if previous is None else previous,
        "open": close,
        "close": close,
        "volume": 1000,
        "traded_value": 20.0 * CRORE,
        "high_52w": 125.0,
        "low_52w": 10.0,
        "market_cap": 2000.0 * CRORE,
        **more,
    }


def days_to(last: date, count: int) -> list[date]:
    """``count`` trading days up to ``last``, newest first."""
    days = [last]
    while len(days) < count:
        days.append(prev_trading_day(days[-1]))
    return days


def load(closes: dict[str, list[float]], last: date = CLOSED, count: int = 70) -> list[date]:
    """Save days on which each share closes at its prices, newest first; the last one goes on."""
    days = days_to(last, count)
    for at, day in enumerate(days):
        rows = []
        for symbol, prices in closes.items():
            price = prices[min(at, len(prices) - 1)]
            rows.append(share(symbol, price, prices[min(at + 1, len(prices) - 1)]))
        store.save_day(day, rows, WEEKEND.replace(tzinfo=None))
    return days


def symbols(found: tuple[list[dict[str, Any]], int]) -> list[str]:
    return [item["symbol"] for item in found[0]]


def at(hour: int, minute: int) -> datetime:
    return datetime(2026, 12, 28, hour, minute)


# --- The rules -------------------------------------------------------------------


def test_a_rising_stock_is_listed_to_buy_though_its_last_day_fell():
    load({"UP": [112, 115, *[110] * 10, 100]})
    ((item,), checked) = swing.at_close(config(), CLOSED, store.loaded_dates())
    assert (item["symbol"], item["side"], item["trend_pct"]) == ("UP", "buy", 12.0)
    assert item["change_pct"] == pytest.approx(-2.61)
    assert checked == 1


@pytest.mark.parametrize(("before", "listed"), [(100, []), (99.9, ["UP"])])
def test_the_trend_must_be_more_than_asked(before, listed):
    load({"UP": [110, *[105] * 19, before]})
    assert symbols(swing.at_close(config(), CLOSED, store.loaded_dates())) == listed


def test_the_trend_is_measured_from_exactly_that_many_trading_days_before():
    # 20 trading days before the last close is the 21st price.
    load({"UP": [120, *[118] * 19, 100, *[119] * 10]})
    ((item,), _checked) = swing.at_close(config(), CLOSED, store.loaded_dates())
    assert item["trend_pct"] == 20.0


def test_a_falling_stock_or_one_below_its_average_is_not_listed():
    load({"UP": [88, *[90] * 19, 100], "TOP": [112, *[130] * 19, 100]})
    assert symbols(swing.at_close(config(), CLOSED, store.loaded_dates())) == []


def test_the_strongest_trend_comes_first():
    # Neither the order of the names nor its reverse.
    prices = {"OLD": 118, "TOP": 112, "UP": 125}
    load({symbol: [last, *[105] * 19, 100] for symbol, last in prices.items()})
    assert symbols(swing.at_close(config(), CLOSED, store.loaded_dates())) == ["UP", "OLD", "TOP"]


def test_a_stock_whose_split_is_on_the_next_session_is_left_out():
    days = load({"UP": [112, *[105] * 19, 100]})
    rows = [share("UP", 112, 105)]
    store.save_day(days[0], rows, WEEKEND.replace(tzinfo=None), [("UP", MONDAY, "BONUS 1:1")])
    assert symbols(swing.at_close(config(), CLOSED, store.loaded_dates())) == []


def test_the_volume_and_delivery_of_the_closed_day_count():
    days = load({"UP": [112, *[105] * 19, 100]})
    store.save_day(days[0], [share("UP", 112, volume=2100)], WEEKEND.replace(tzinfo=None))
    store.save_deliveries(days[0], {"UP": 60.0})
    store.save_deliveries(days[1], {"UP": 10.0})
    wants = config(volume={"on": True, "times": 2}, delivery={"on": True, "min_pct": 50})
    ((item,), _checked) = swing.at_close(wants, CLOSED, store.loaded_dates())
    # The average it is compared with stops the day before.
    assert (item["compared_volume"], item["volume_rule"]) == (1000.0, "full_day")


def test_a_swing_filter_can_only_buy():
    raw = filters.default_config("swing").to_dict()
    assert filters.parse_config(raw, "swing").direction == "buy"
    with pytest.raises(filters.FilterConfigError, match="only be bought"):
        filters.parse_config({**raw, "direction": "both"}, "swing")


def test_filters_look_back_as_far_as_the_longest_that_is_on():
    assert filters.days_back(filters.default_config()) == 30
    assert filters.days_back(filters.default_config("swing")) == 50
    assert filters.days_back(config(trend={"days": 60})) == 60
    assert filters.days_back(config(trend={"on": False, "days": 60})) == 30


def test_the_intraday_list_can_ask_for_a_trend_down():
    daily = filters.DailyFigures("A", "A", None, None, None, None, None, None, False)
    raw = filters.default_config().to_dict()
    for key in raw["filters"]:
        raw["filters"][key]["on"] = key == "trend"
    wants = filters.parse_config(raw)
    today = filters.Quote(90, 100, None, 0)
    for then, side in ((100.0, "sell"), (94.0, None), (None, None)):
        figures = filters.DailyFigures(
            **{**{name: getattr(daily, name) for name in daily.__slots__}, "trend_close": then}
        )
        assert filters.side_before_volume(figures, today, wants) == side


# --- Making it -------------------------------------------------------------------


@pytest.fixture
def morning(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(swing, "now_ist", lambda: MORNING)
    store.save_settings(USER, config().to_dict(), True, MORNING.replace(tzinfo=None), "swing")


def test_todays_list_is_made_from_the_last_close_and_leaves_the_intraday_list_alone(morning):
    load({"UP": [112, *[105] * 19, 100], "GONE": [130, *[105] * 19, 100]})
    swing.make(USER)
    found = store.get_list(USER, MONDAY, "swing")
    assert found is not None
    # GONE is not a stock the broker lists.
    assert [(row["symbol"], row["trend_pct"]) for row in found["stocks"]] == [("UP", 12.0)]
    assert (found["checked"], found["not_checked"], found["problem"]) == (2, 1, None)
    assert store.get_list(USER, MONDAY) is None


def test_a_removed_stock_stays_off_when_the_list_is_made_again(morning):
    load({"UP": [112, *[105] * 19, 100]})
    swing.make(USER)
    found = store.get_list(USER, MONDAY, "swing")
    assert found is not None
    assert store.set_removed(USER, MONDAY, "UP", True) is True
    swing.make(USER)
    again = store.get_list(USER, MONDAY, "swing")
    assert again is not None and [row["removed"] for row in again["stocks"]] == [True]


@pytest.mark.parametrize(
    ("days", "stocks", "words"),
    [(40, {"UP"}, None), (10, {"UP"}, "not loaded yet"), (40, set(), "Open Master Contract")],
)
def test_why_todays_list_could_not_be_made_is_kept(morning, monkeypatch, days, stocks, words):
    load({"UP": [112, *[105] * 19, 100]}, count=days)
    monkeypatch.setattr(scan, "listed_symbols", lambda *_args: frozenset(stocks))
    swing.make(USER)
    found = store.get_list(USER, MONDAY, "swing")
    assert found is not None
    assert (found["scanned_at"] is None) is (words is not None)
    assert found["problem"] is None if words is None else words in found["problem"]


def test_no_list_is_made_on_a_day_the_market_is_closed(morning, monkeypatch):
    load({"UP": [112, *[105] * 19, 100]})
    monkeypatch.setattr(swing, "now_ist", lambda: WEEKEND)
    swing.make(USER)
    found = store.get_list(USER, WEEKEND.date(), "swing")
    assert found is not None and "closed today" in found["problem"]


def swing_day() -> dict[str, Any]:
    found = store.get_list(USER, MONDAY, "swing")
    assert found is not None
    return found


def off() -> dict[str, bool]:
    return {row["symbol"]: row["removed"] for row in swing_day()["stocks"]}


def test_only_the_strongest_the_broker_has_are_kept(morning):
    # GONE is stronger than both, but the broker does not list it.
    prices = {"GONE": 140, "OLD": 118, "TOP": 125, "UP": 112}
    load({symbol: [last, *[105] * 19, 100] for symbol, last in prices.items()})
    store.save_settings(
        USER, config(strongest={"most": 2}).to_dict(), True, MORNING.replace(tzinfo=None), "swing"
    )
    swing.make(USER)
    assert list(off()) == ["TOP", "OLD"]


@pytest.fixture
def opened(morning, monkeypatch: pytest.MonkeyPatch) -> dict[str, float]:
    """A swing list of UP and TOP, and today's prices, which the test sets."""
    load({"UP": [112, *[105] * 19, 100], "TOP": [125, *[105] * 19, 100]})
    swing.make(USER)
    prices = {"UP": 113.0, "TOP": 126.0}
    before = {"UP": 112.0, "TOP": 125.0}

    def quotes(symbols: list[str], _key: str) -> dict[str, filters.Quote]:
        return {
            name: filters.Quote(prices[name], before[name], None, 1)
            for name in symbols
            if name in prices
        }

    monkeypatch.setattr(scan, "live_quotes", quotes)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    return prices


def test_a_stock_that_falls_is_off_the_list_until_it_recovers(opened):
    opened["UP"] = 112 * 0.94
    swing.check(USER)
    assert off() == {"TOP": False, "UP": True}
    assert next(row for row in swing_day()["stocks"] if row["symbol"] == "UP")["price"] == (
        pytest.approx(105.28)
    )
    opened["UP"] = 112 * 0.96
    swing.check(USER)
    assert off() == {"TOP": False, "UP": False}


def test_a_stock_for_a_sell_today_is_not_a_swing_stock(opened):
    sold = {
        **dict.fromkeys(("volume",), 1000),
        **{"symbol": "TOP", "name": "X", "side": "sell", "price": 1.0, "change_pct": -6.0},
        **{"compared_volume": None, "volume_rule": "off", "market_cap": None},
    }
    store.save_list(USER, MONDAY, [sold], (1, 0), at(9, 30))
    swing.check(USER)
    assert off() == {"TOP": True, "UP": False}


@pytest.mark.parametrize("by_trader", [True, False])
def test_the_traders_own_choice_outlasts_a_check(opened, by_trader):
    opened["UP"] = 112 * 0.94
    if by_trader:
        store.set_removed(USER, MONDAY, "TOP", True)
    swing.check(USER)
    store.set_removed(USER, MONDAY, "UP", False)
    swing.check(USER)
    assert off() == {"TOP": by_trader, "UP": False}


def test_a_traded_stock_stays_and_one_without_a_price_is_left_as_it_is(opened, monkeypatch):
    opened["UP"] = 112 * 0.9
    del opened["TOP"]
    monkeypatch.setattr(trade_desk_db, "active_trades", lambda _user: [{"signal_symbol": "UP"}])
    swing.check(USER)
    assert off() == {"TOP": False, "UP": False}


def test_nothing_is_bought_from_the_list_before_it_was_checked(opened):
    run = {"user_id": USER, "kind": "swing"}
    assert signals._allowed(run, swing_setup(), MONDAY) == {}
    assert signals._allowed(run, swing_setup("chosen"), MONDAY) == {("OLD", "NSE"): "both"}
    opened["UP"] = 100
    swing.check(USER)
    assert signals._allowed(run, swing_setup(), MONDAY) == {("TOP", "NSE"): "buy"}


def test_a_check_without_prices_says_so_and_is_tried_again(opened):
    opened.clear()
    swing.check(USER)
    found = swing_day()
    assert "sent no price" in found["problem"]
    assert store.is_checked(found) is False
    failed = {**found, "attempted_at": at(9, 16)}
    assert schedule.check_due(failed, at(9, 17)) is False
    assert schedule.check_due(failed, at(9, 18)) is True


@pytest.mark.parametrize(
    ("checked", "now", "due"),
    [
        (at(0, 0), at(9, 15), False),
        (at(0, 0), at(9, 16), True),
        (at(0, 0), at(15, 30), False),
        (at(9, 16), at(9, 17), False),
    ],
)
def test_when_the_first_check_is_due(checked, now, due):
    today = {"trade_date": MONDAY, "scanned_at": at(8, 0), "checked_at": checked}
    assert schedule.check_due({**today, "problem": None, "attempted_at": at(8, 0)}, now) is due


def test_an_older_install_gets_the_new_column_once(tmp_path):
    from sqlalchemy import text

    from database.engine_factory import create_db_engine

    engine = create_db_engine(f"sqlite:///{tmp_path}/old.db")
    assert store.needs_swing_checks(engine) is False
    store.Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE swing_day_items DROP COLUMN removed_at"))
    assert store.ensure_swing_checks(engine) is True
    assert store.ensure_swing_checks(engine) is False
    engine.dispose()


# --- One list from the two ---------------------------------------------------------


def row(symbol: str, side: str = "buy", removed: bool = False, **more: Any) -> dict[str, Any]:
    return {"symbol": symbol, "side": side, "removed": removed, "trend_pct": None, **more}


def test_a_stock_on_both_lists_is_one_row():
    day = [row("A", price=1), row("B", "sell"), row("C", removed=True), row("D")]
    day.append(row("F", "sell"))
    swings = [
        row("A", price=2, trend_pct=9.0),
        row("B", removed=True, trend_pct=8.0),
        row("C", trend_pct=7.0),
        row("E", trend_pct=6.0),
        # Not yet checked against today's prices.
        row("F", trend_pct=5.0),
    ]
    found = {each["symbol"]: each for each in together.rows(day, swings)}
    assert {name: each["hold"] for name, each in found.items()} == {
        "A": "both",
        "B": "day",
        "C": "swing",
        "D": "day",
        "E": "swing",
        "F": "day",
    }
    assert (found["A"]["price"], found["A"]["trend_pct"]) == (1, 9.0)
    assert found["C"]["removed"] is False
    assert found["B"]["side"] == "sell"


# --- The clock -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("today", "now", "due"),
    [
        (None, at(7, 59), False),
        (None, at(8, 0), True),
        (None, at(15, 31), False),
        ({"scanned_at": at(8, 0), "attempted_at": at(8, 0)}, at(9, 0), False),
        ({"scanned_at": None, "attempted_at": at(8, 0)}, at(8, 1), False),
        ({"scanned_at": None, "attempted_at": at(8, 0)}, at(8, 2), True),
    ],
)
def test_when_the_swing_list_is_due(today, now, due):
    assert schedule.swing_due(today, now) is due


@pytest.mark.parametrize("saved", filters.KINDS)
def test_one_switch_makes_both_lists(monkeypatch, saved):
    jobs: list[tuple[str, str]] = []
    monkeypatch.setattr(schedule, "run_job", lambda job, user: jobs.append((job, user)))
    monkeypatch.setattr(schedule, "now_ist", lambda: MORNING + timedelta(hours=1))
    schedule.tick()
    assert jobs == []
    # An older version could turn on only one of them.
    store.save_settings(USER, filters.default_config(saved).to_dict(), True, at(8, 0), saved)
    schedule.tick()
    assert jobs == [("load", USER), ("swing", USER), ("scan", USER)]


def test_the_days_loaded_cover_both_lists():
    assert schedule.days_needed(USER) == 51
    store.save_settings(USER, config(trend={"days": 60}).to_dict(), False, at(8, 0), "swing")
    assert schedule.days_needed(USER) == 61


# --- The page --------------------------------------------------------------------


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> FlaskClient:
    monkeypatch.setattr("utils.session.is_session_valid", lambda: True)
    monkeypatch.setattr("blueprints.stock_trading.now_ist", lambda: WEEKEND)
    app = Flask(__name__)
    app.secret_key = "test"
    limiter.init_app(app)
    app.register_blueprint(stock_trading_bp)
    made = app.test_client()
    with made.session_transaction() as session:
        session["user"] = USER
    return made


API = "/stock-trading/api"


def data(client: FlaskClient, path: str) -> Any:
    reply = client.get(f"{API}/{path}").json
    assert reply is not None
    return reply["data"]


def test_both_lists_are_saved_and_tried_together(client):
    load({"UP": [112, *[105] * 19, 100], "TOP": [125, *[105] * 19, 100]}, count=40)
    day = filters.default_config().to_dict()
    swinging = config().to_dict()
    for key in filters.SHARED:
        day["filters"][key] = swinging["filters"][key]
    day["filters"]["volume"]["on"] = False
    configs = {"stock": day, "swing": swinging}
    reply = client.put(f"{API}/settings", json={"configs": configs, "enabled": True})
    assert reply.status_code == 200
    state = data(client, "state")
    assert (state["configs"], state["enabled"]) == (configs, True)
    assert (state["nse"]["ready"], state["nse"]["days_needed"]) == (True, 31)
    assert store.users_with_daily_lists() == [USER]
    found = client.post(f"{API}/try", json={"configs": configs}).json["data"]
    assert found["trade_date"] == "2026-12-24"
    # Both rose that day, and both have the trend.
    assert [(row["symbol"], row["hold"]) for row in found["stocks"]] == [
        ("TOP", "both"),
        ("UP", "both"),
    ]


class Later:
    """Stands in for the scheduler: keeps the job until the test runs it."""

    def __init__(self) -> None:
        self.jobs: list[tuple[Any, tuple[Any, ...]]] = []

    def start(self) -> Later:
        return self

    def add_job(self, job: Any, *, args: tuple[Any, ...], **_kwargs: Any) -> None:
        self.jobs.append((job, args))


def test_a_past_days_list_comes_from_the_close_before_it(client, monkeypatch):
    # TOP passes only on the day itself, which nobody knew that morning.
    load({"UP": [112, 112, *[105] * 19, 100], "TOP": [125, 100, *[100] * 20]})
    store.save_settings(USER, config().to_dict(), False, at(8, 0), "swing")
    later = Later()
    monkeypatch.setattr("services.strategy_module.scheduler.start", later.start)
    for module in (past_list, wanted, swing):
        monkeypatch.setattr(module, "now_ist", lambda: WEEKEND)

    def no_file(_day: date) -> None:
        raise nse_daily.NotPublished("NSE's file is not out yet.")

    monkeypatch.setattr(nse_daily, "fetch_file", no_file)
    assert client.post(f"{API}/days/2026-12-24/list").status_code == 202
    assert data(client, "days/2026-12-24")["making"]["stage"] == "Starting"
    ((job, args),) = later.jobs
    job(*args)
    day = data(client, "days/2026-12-24")
    (row,) = day["list"]["stocks"]
    assert (row["symbol"], row["price"], row["joined_at"][11:16]) == ("UP", 112, "08:00")
    assert day["list"]["made_later"] is True
    listed = {row["date"]: row["listed"] for row in data(client, "days?month=2026-12")}
    assert (listed["2026-12-24"], listed["2026-12-23"]) == (1, None)


def test_filters_for_every_stock_count_for_both_lists_though_saved_apart():
    day = filters.default_config().to_dict()
    day["filters"]["price"].update(min=200)
    store.save_settings(USER, day, True, at(8, 0))
    store.save_settings(USER, config().to_dict(), False, at(8, 0), "swing")
    found, _enabled = scan.settings_for(USER, "swing")
    assert (found.number("price", "min"), found.number("moving_average", "days")) == (200, 20)


# --- Who uses it -----------------------------------------------------------------


def swing_setup(stocks: str = "filters") -> dict[str, Any]:
    setup = starting_setup("average_cross", "swing")
    setup["entry"].update(stocks=stocks, symbols="OLD" if stocks == "chosen" else "")
    return parse_setup(setup, "swing")


def test_a_running_swing_strategy_watches_the_swing_list():
    row = {
        **dict.fromkeys(("volume",), 1000),
        "name": "X",
        "side": "buy",
        "price": 1.0,
        "change_pct": 1.0,
        "compared_volume": None,
        "volume_rule": "off",
        "market_cap": None,
    }
    store.save_list(USER, MONDAY, [{**row, "symbol": "OLD"}], (1, 0), at(9, 30))
    store.save_list(USER, MONDAY, [{**row, "symbol": "UP"}], (1, 0), at(8, 0), "swing")
    run = {"user_id": USER, "kind": "swing"}
    assert signals.watched(run, swing_setup(), MONDAY) == {("UP", "NSE"): "buy"}
    intraday = {"user_id": USER, "kind": "stock"}
    assert signals.watched(intraday, starting_setup(), MONDAY) == {("OLD", "NSE"): "buy"}


@pytest.mark.parametrize(("enabled", "ok"), [(False, False), (True, True)])
def test_a_swing_strategy_starts_only_when_its_list_is_made_every_day(enabled, ok):
    store.save_settings(USER, config().to_dict(), enabled, at(8, 0), "swing")
    asked = checks.Asked(USER, "swing", 1, swing_setup(), "sandbox", MORNING, "key")
    found = checks._stocks(asked)
    assert found.ok is ok
    assert ("in Settings, under Stocks" in found.words) is not ok


class Broker:
    """Daily candles for each stock, and what was asked for."""

    def __init__(self, closes: dict[str, list[float]], days: list[date]) -> None:
        self.closes, self.days = closes, days
        self.asked: set[str] = set()

    def history(
        self, symbol: str, _exchange: str, interval: str, start: str, end: str, **_: Any
    ) -> tuple[bool, dict[str, Any], int]:
        self.asked.add(symbol)
        rows = []
        for at_, day in enumerate(self.days):
            if start <= day.isoformat() <= end and interval == "D":
                price = self.closes[symbol][min(at_, len(self.closes[symbol]) - 1)]
                opens = datetime(day.year, day.month, day.day, tzinfo=IST)
                bar = dict.fromkeys(("open", "high", "low", "close"), price)
                rows.append({"timestamp": int(opens.timestamp()), **bar, "volume": 1000})
        return True, {"data": rows[::-1]}, 200


@pytest.fixture
def broker(monkeypatch: pytest.MonkeyPatch) -> Broker:
    closes = {
        "UP": [112.0, *[105.0] * 19, 100.0],
        "TOP": [125.0, *[105.0] * 19, 100.0],
        "OLD": [100.0],
    }
    days = load(closes, count=80)
    for at_, day in enumerate(days[:5]):
        ranges = {
            name: (prices[min(at_, 20) if len(prices) > 1 else 0],) * 2
            for name, prices in closes.items()
        }
        store.db_session.bulk_insert_mappings(
            store.NseDayRange,
            [
                {"trade_date": day, "symbol": name, "high": high, "low": low}
                for name, (high, low) in ranges.items()
            ],
        )
    store.db_session.commit()
    fake = Broker(closes, days)
    monkeypatch.setattr(history_service, "get_history", fake.history)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    for module in (past_test, past_candles, wanted, swing):
        monkeypatch.setattr(module, "now_ist", lambda: WEEKEND)

    def no_file(_day: date) -> None:
        raise nse_daily.NotPublished("NSE's file is not out yet.")

    monkeypatch.setattr(nse_daily, "fetch_file", no_file)
    store.save_settings(USER, config().to_dict(), False, at(8, 0), "swing")
    return fake


def tested(days: int, stocks: str = "filters") -> dict[str, Any]:
    raw = {"days": days, "symbols": [], "worse_pct": 0}
    request = wanted.parse_request(raw, {"A": swing_setup(stocks)}, "swing", WEEKEND)
    test_id = trade_setups_db.begin_test(USER, request.to_dict(), at(8, 0))
    assert test_id is not None
    past_test.run(test_id, USER, request)
    found = trade_setups_db.get_test(USER, test_id)
    assert found is not None
    return found


def test_a_past_test_trades_the_swing_list_of_each_day(broker):
    test = tested(3)
    assert (test["status"], test["problem"]) == ("done", None)
    # Only the last close passes, and stocks the filters never found are not downloaded.
    assert test["result"]["listed"] == [0, 0, 2]
    assert broker.asked == {"UP", "TOP"}


def test_a_past_test_on_the_swing_list_goes_back_as_far_as_nses_files(broker):
    test = tested(61)
    assert test["status"] == "failed"
    assert "up to 60 trading days" in test["problem"]
