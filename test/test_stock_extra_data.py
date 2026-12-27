"""Delivery percentage, company figures from the trader's file, and one stock's details."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pytest
from flask import Flask
from flask.testing import FlaskClient

from blueprints.stock_trading import stock_trading_bp
from database import stock_filter_db as store
from limiter import limiter
from services.stock_filter import delivery, filters, nse_daily, scan, schedule
from services.stock_filter import fundamentals as company
from services.stock_filter.clock import IST
from services.stock_filter.fundamentals import FileRefused
from services.trade_setups import past_candles

DAY = date(2026, 12, 24)
BEFORE = date(2026, 12, 23)
NOW = datetime(2026, 12, 25, 10, 0, tzinfo=IST)
HEADER = "SYMBOL, SERIES, DATE1, PREV_CLOSE, TTL_TRD_QNTY, DELIV_QTY, DELIV_PER"


@pytest.fixture(autouse=True)
def clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    store.init_db()

    def wipe() -> None:
        store.db_session.rollback()
        for table in reversed(store.Base.metadata.sorted_tables):
            store.db_session.execute(table.delete())
        store.db_session.commit()
        store.db_session.remove()

    wipe()
    monkeypatch.setattr(schedule, "_last_load", None)
    yield
    wipe()


def delivery_file(extra: str = "", stated: str = "24-Dec-2026", count: int = 1000) -> bytes:
    lines = [f"S{n}, EQ, {stated}, 100, 1000, 500, 50.25" for n in range(count)]
    return "\n".join([HEADER, *lines, extra]).encode()


def with_filter(key: str, **values: Any) -> filters.FilterConfig:
    raw = filters.default_config().to_dict()
    raw["filters"][key].update(on=True, **values)
    return filters.parse_config(raw)


def share(symbol: str = "ABC", **changes: Any) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "name": f"{symbol} LTD",
        "previous_close": 100.0,
        "open": 101.0,
        "close": 107.0,
        "volume": 5000,
        "traded_value": 5e8,
        "high_52w": 120.0,
        "low_52w": 60.0,
        "market_cap": 2e10,
        **changes,
    }


def past_days(count: int = 31) -> list[date]:
    """Loads NSE's figures for the newest ``count`` trading days."""
    days: list[date] = []
    day = DAY
    while len(days) < count:
        days.append(day)
        store.save_day(
            day, [share(volume=1000 if len(days) > 1 else 5000)], datetime(2026, 12, 24, 20)
        )
        day = nse_daily.prev_trading_day(day)
    return days


# --- NSE's delivery file ---------------------------------------------------------


def test_the_delivery_file_is_read_for_its_equity_shares():
    found = delivery.parse_file(
        delivery_file("\nABC, EQ, 24-Dec-2026, 1, 1, 1, 71.14\nXYZ, BE, 24-Dec-2026, 1, 1, -, -"),
        DAY,
    )
    assert (found["ABC"], found["S0"], "XYZ" in found) == (71.14, 50.25, False)


@pytest.mark.parametrize(
    ("content", "said"),
    [
        (delivery_file(stated="23-Dec-2026"), "another day"),
        (delivery_file(count=999), "incomplete"),
        (b"<html>Access denied</html>\nno", "could not be read"),
    ],
)
def test_a_wrong_delivery_file_is_refused(content, said):
    with pytest.raises(nse_daily.NseDataError, match=said):
        delivery.parse_file(content, DAY)


def test_only_missing_days_are_downloaded(monkeypatch):
    asked: list[str] = []

    def download(url: str, _day: date) -> bytes:
        asked.append(url)
        return delivery_file()

    monkeypatch.setattr(delivery, "download", download)
    assert delivery.load([DAY, DAY]) == 1
    assert delivery.load([DAY]) == 0
    assert asked == [
        "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_24122026.csv"
    ]
    assert store.deliveries_on(DAY)["S0"] == 50.25


def test_a_failed_delivery_file_keeps_the_days_already_loaded(monkeypatch):
    def download(_url: str, day: date) -> bytes:
        if day == DAY:
            return delivery_file()
        raise nse_daily.NotPublished("none")

    monkeypatch.setattr(delivery, "download", download)
    monkeypatch.setattr(delivery.time, "sleep", lambda _seconds: None)
    with pytest.raises(nse_daily.NotPublished, match="delivery file for 23 December 2026"):
        delivery.load([DAY, BEFORE])
    assert store.delivery_dates() == {DAY}


# --- The filters -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "values", "figure", "passes"),
    [
        ("delivery", {"min_pct": 40}, {"delivery_pct": 40.01}, True),
        ("delivery", {"min_pct": 40}, {"delivery_pct": 40.0}, False),
        ("delivery", {"min_pct": 40}, {"delivery_pct": None}, False),
        ("pe", {"max": 25}, {"pe": 25.0}, True),
        ("pe", {"max": 25}, {"pe": 25.01}, False),
        ("pe", {"max": 25}, {"pe": None}, False),
    ],
)
def test_the_new_filters(key, values, figure, passes):
    daily = filters.DailyFigures(
        "ABC", "ABC LTD", 2e10, 1000.0, 2e8, 100.0, 110.0, 50.0, False, **figure
    )
    assert filters.passes_daily(daily, with_filter(key, **values)) is passes


def test_a_try_uses_the_delivery_known_that_morning():
    past_days()
    store.save_deliveries(DAY, {"ABC": 10.0})
    config = with_filter("delivery", min_pct=40)
    with pytest.raises(scan.ScanError, match="delivery figures are not loaded"):
        scan.try_on_last_day(config, NOW)
    store.save_deliveries(BEFORE, {"ABC": 60.0})
    assert [stock["symbol"] for stock in scan.try_on_last_day(config, NOW)["stocks"]] == ["ABC"]


def test_the_pe_filter_says_when_there_is_no_file():
    past_days()
    config = with_filter("pe", max=25)
    with pytest.raises(scan.ScanError, match="company figures file"):
        scan.try_on_last_day(config, NOW)
    store.save_fundamentals({"ABC": {"P/E": 26.0}}, datetime(2026, 12, 24))
    assert scan.try_on_last_day(config, NOW)["stocks"] == []
    store.save_fundamentals({"ABC": {"P/E": 24.0}}, datetime(2026, 12, 24))
    assert len(scan.try_on_last_day(config, NOW)["stocks"]) == 1


# --- The trader's file ---------------------------------------------------------------


def test_a_screener_export_is_read_with_its_columns_in_order():
    text = (
        "\ufeffName,NSE Code,Price to Earning,Market Capitalization,ROE %,Industry\n"
        'State Bank,SBIN,9.5,"7,12,345.6",17.2%,Banks\n'
        "Loss Maker,lossco-eq,-4,100,,Steel\n"
        "No Code,,5,1,1,None\n"
    )
    found = company.parse_file(text)
    assert list(found["SBIN"].items()) == [
        ("Price to Earning", 9.5),
        ("Market Capitalization", 712345.6),
        ("ROE %", 17.2),
    ]
    assert company.pe_of(found["SBIN"]) == 9.5
    assert company.pe_of(found["LOSSCO"]) is None
    assert set(found) == {"SBIN", "LOSSCO"}


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("", "empty"),
        (None, "empty"),
        ("Name,P/E\nSBI,9", "NSE Code or Symbol"),
        ("Symbol,Industry\nSBIN,Banks", "No stock with numbers"),
        ("x" * (company.MOST_TEXT + 1), "too large"),
    ],
)
def test_a_file_that_cannot_be_used_is_refused(text, said):
    with pytest.raises(FileRefused, match=said):
        company.parse_file(text)


# --- One stock's details and the routes -------------------------------------------------


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> FlaskClient:
    app = Flask(__name__)
    app.secret_key = "test"
    limiter.init_app(app)
    app.register_blueprint(stock_trading_bp)
    monkeypatch.setattr("utils.session.is_session_valid", lambda: True)
    monkeypatch.setattr("blueprints.stock_trading.now_ist", lambda: NOW)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    made = app.test_client()
    with made.session_transaction() as session:
        session["user"], session["logged_in"] = "me", True
    return made


def rising(count: int) -> past_candles.Candles:
    begins = datetime(2026, 12, 24, 9, 15, tzinfo=IST)
    times = [int((begins - timedelta(days=back)).timestamp()) for back in range(count)][::-1]
    prices = np.arange(1.0, count + 1)
    return past_candles.Candles(
        time=np.array(times),
        open=prices,
        high=prices,
        low=prices,
        close=prices,
        volume=np.ones(count),
        minutes=past_candles.WHOLE_DAY,
    )


def test_details_bring_everything_known_together(client, monkeypatch):
    past_days()
    store.save_deliveries(DAY, {"ABC": 61.5})
    store.save_fundamentals({"ABC": {"P/E": 24.0, "ROE": 11.0}}, datetime(2026, 12, 24))
    monkeypatch.setattr(past_candles, "load", lambda *_args: rising(60))
    data = client.get("/stock-trading/api/stocks/abc").json["data"]
    assert data["nse"]["delivery_pct"] == 61.5
    assert data["nse"]["average_volume"] == pytest.approx((5000 + 29 * 1000) / 30)
    assert data["chart"] == {
        "date": "2026-12-24",
        "averages": [
            {"days": 20, "value": 50.5},
            {"days": 50, "value": 35.5},
            {"days": 200, "value": None},
        ],
        "rsi": 100.0,
        "supertrend_up": True,
    }
    assert data["company"] == [{"name": "P/E", "value": 24.0}, {"name": "ROE", "value": 11.0}]


def test_details_without_a_broker_still_show_the_rest(client, monkeypatch):
    past_days()

    def refused(*_args: Any) -> None:
        raise past_candles.CandlesUnavailable("Log in to your broker first.")

    monkeypatch.setattr(past_candles, "load", refused)
    data = client.get("/stock-trading/api/stocks/ABC").json["data"]
    assert (data["chart"], data["chart_problem"]) == (None, "Log in to your broker first.")
    assert data["nse"]["name"] == "ABC LTD"
    assert client.get("/stock-trading/api/stocks/NOPE").status_code == 404


def test_uploading_a_file_replaces_the_last_one(client):
    put = client.put
    address = "/stock-trading/api/company-figures"
    assert put(address, json={"text": "Symbol,P/E\nSBIN,9\nINFY,-2"}).json["data"] == {
        "companies": 2,
        "with_pe": 1,
    }
    assert put(address, json={"text": "Symbol,P/E\nTCS,30"}).status_code == 200
    assert set(store.fundamentals()) == {"TCS"}
    assert put(address, json={"text": "nothing"}).status_code == 400
    assert put(address, json=["Symbol"]).status_code == 400
    assert set(store.fundamentals()) == {"TCS"}
    state = client.get("/stock-trading/api/state").json["data"]
    assert state["company_file"]["companies"] == 1
    assert state["nse"]["delivery_ready"] is True


def test_the_page_is_told_when_delivery_figures_are_missing(client):
    past_days(2)
    state = client.get("/stock-trading/api/state").json["data"]
    assert state["nse"]["delivery_ready"] is False
