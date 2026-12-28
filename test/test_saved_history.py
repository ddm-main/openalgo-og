"""Past candles are downloaded once, saved, and only the newer days are asked for after that."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.exc import OperationalError

from database import price_history_db as store
from services import history_service, saved_history

IST = ZoneInfo("Asia/Kolkata")
#: Monday 21 to Thursday 24 December 2026 traded. This Friday did not, and then came the weekend.
HOLIDAY = date(2026, 12, 25)


def candle(day: date, price: float = 100.0, hour: int = 10) -> dict[str, Any]:
    moment = datetime(day.year, day.month, day.day, hour, tzinfo=IST)
    return {
        "timestamp": int(moment.timestamp()),
        "open": price,
        "high": price + 1,
        "low": price - 1,
        "close": price,
        "volume": 500,
        "oi": 0,
    }


class Broker:
    """A broker with one candle on each trading day, which notes what it is asked for."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []
        self.closed = {HOLIDAY}
        self.price = 100.0
        self.refuse = False

    def answer(self, *args: Any) -> tuple[bool, dict[str, Any], int]:
        first, last = args[-2:]
        self.asked.append((first, last))
        if self.refuse:
            return False, {"status": "error", "message": "No connection"}, 500
        day, rows = date.fromisoformat(first), []
        while day <= date.fromisoformat(last):
            if day.weekday() < 5 and day not in self.closed:
                rows.append(candle(day, self.price))
            day += timedelta(days=1)
        return True, {"status": "success", "data": rows}, 200


@pytest.fixture
def broker(monkeypatch: pytest.MonkeyPatch) -> Iterator[Broker]:
    store.Base.metadata.drop_all(store.engine)
    store.Base.metadata.create_all(store.engine)
    fake = Broker()
    monkeypatch.setattr(history_service, "get_history_with_auth", fake.answer)
    monkeypatch.setattr(history_service, "_enforce_rate_limit", lambda **_kwargs: None)
    monkeypatch.setattr(
        saved_history, "is_trading_day", lambda day: day.weekday() < 5 and day != HOLIDAY
    )
    at(monkeypatch, datetime(2026, 12, 28, 11, 0))
    yield fake
    store.Base.metadata.drop_all(store.engine)


def at(monkeypatch: pytest.MonkeyPatch, moment: datetime) -> None:
    monkeypatch.setattr(saved_history, "_now", lambda: moment)


def ask(first: str, last: str, **changes: Any) -> tuple[bool, dict[str, Any], int]:
    request = {"symbol": "SBIN", "exchange": "NSE", "interval": "5m", "broker": "kotak"}
    return history_service.get_history(
        **(request | changes), start_date=first, end_date=last, auth_token="token"
    )


def days(result: tuple[bool, dict[str, Any], int]) -> list[int]:
    return [datetime.fromtimestamp(row["timestamp"], IST).day for row in result[1]["data"]]


def test_past_days_are_downloaded_once(broker):
    first = ask("2026-12-21", "2026-12-27")
    second = ask("2026-12-21", "2026-12-27")

    assert days(first) == [21, 22, 23, 24]
    assert second == first
    assert broker.asked == [("2026-12-21", "2026-12-27")]


def test_only_today_is_asked_for_once_the_past_is_saved(broker):
    first = ask("2026-12-21", "2026-12-28")
    broker.price = 105.0
    second = ask("2026-12-21", "2026-12-28")

    assert broker.asked == [("2026-12-21", "2026-12-28"), ("2026-12-28", "2026-12-28")]
    assert days(second) == days(first) == [21, 22, 23, 24, 28]
    assert [row["close"] for row in second[1]["data"]] == [100.0, 100.0, 100.0, 100.0, 105.0]


def test_todays_candles_are_never_saved(broker):
    ask("2026-12-21", "2026-12-28")

    saved = store.read(store.Series("kotak", "NSE", "SBIN", "5m"))
    assert saved is not None
    assert (saved.first_day, saved.last_day) == (date(2026, 12, 21), date(2026, 12, 24))


def test_older_days_are_added_in_front(broker):
    ask("2026-12-23", "2026-12-27")
    result = ask("2026-12-21", "2026-12-27")

    assert broker.asked[1:] == [("2026-12-21", "2026-12-22")]
    assert days(result) == [21, 22, 23, 24]
    ask("2026-12-21", "2026-12-27")
    assert len(broker.asked) == 2


def test_the_next_day_asks_from_the_last_saved_day(broker, monkeypatch):
    ask("2026-12-21", "2026-12-28")
    at(monkeypatch, datetime(2026, 12, 29, 11, 0))
    result = ask("2026-12-21", "2026-12-29")

    assert broker.asked[1:] == [("2026-12-24", "2026-12-29")]
    assert days(result) == [21, 22, 23, 24, 28, 29]
    ask("2026-12-21", "2026-12-29")
    assert broker.asked[2:] == [("2026-12-29", "2026-12-29")]


def test_a_split_downloads_everything_afresh(broker, monkeypatch):
    ask("2026-12-21", "2026-12-28")
    at(monkeypatch, datetime(2026, 12, 29, 11, 0))
    broker.price = 50.0
    result = ask("2026-12-21", "2026-12-29")

    assert broker.asked[1:] == [("2026-12-24", "2026-12-29"), ("2026-12-21", "2026-12-29")]
    assert {row["close"] for row in result[1]["data"]} == {50.0}


def test_candles_saved_before_the_open_are_checked_again_after_it(broker, monkeypatch):
    at(monkeypatch, datetime(2026, 12, 28, 0, 30))
    ask("2026-12-21", "2026-12-27")
    ask("2026-12-21", "2026-12-27")
    assert len(broker.asked) == 1

    at(monkeypatch, datetime(2026, 12, 28, 9, 0))
    broker.price = 50.0
    result = ask("2026-12-21", "2026-12-27")

    assert {row["close"] for row in result[1]["data"]} == {50.0}


def test_a_day_the_broker_had_not_sent_yet_is_asked_for_again(broker):
    broker.closed.add(date(2026, 12, 24))
    assert days(ask("2026-12-21", "2026-12-27")) == [21, 22, 23]
    broker.closed.discard(date(2026, 12, 24))

    assert days(ask("2026-12-21", "2026-12-27")) == [21, 22, 23, 24]


def test_a_refused_download_is_an_error_and_not_the_saved_part(broker):
    ask("2026-12-21", "2026-12-27")
    broker.refuse = True

    assert ask("2026-12-21", "2026-12-28") == (
        False,
        {"status": "error", "message": "No connection"},
        500,
    )


@pytest.mark.parametrize(
    "changes",
    [{"broker": "zerodha"}, {"symbol": "INFY"}, {"exchange": "BSE"}, {"interval": "15m"}],
)
def test_other_candles_are_not_mixed_in(broker, changes):
    ask("2026-12-21", "2026-12-27")
    ask("2026-12-21", "2026-12-27", **changes)

    assert len(broker.asked) == 2


@pytest.mark.parametrize("changes", [{"interval": "W"}, {"interval": "5s"}, {"save": False}])
def test_candles_that_are_not_saved_are_asked_for_each_time(broker, changes):
    ask("2026-12-21", "2026-12-27", **changes)
    ask("2026-12-21", "2026-12-27", **changes)

    assert broker.asked == [("2026-12-21", "2026-12-27")] * 2


def test_an_invalid_key_is_refused_though_the_candles_are_saved(broker, monkeypatch):
    ask("2026-12-21", "2026-12-27")

    def no_one(_key: str, include_feed_token: bool = False) -> tuple[None, ...]:
        return (None, None, None) if include_feed_token else (None, None)

    monkeypatch.setattr(history_service, "get_auth_token_broker", no_one)
    ok, _response, code = history_service.get_history(
        "SBIN", "NSE", "5m", "2026-12-21", "2026-12-27", api_key="wrong"
    )

    assert (ok, code) == (False, 403)


def test_a_database_that_cannot_be_used_downloads_as_before(broker, monkeypatch):
    def broken(*_args: Any) -> None:
        raise OperationalError("select", {}, Exception("no such table"))

    monkeypatch.setattr(store, "read", broken)
    monkeypatch.setattr(store, "save", broken)

    assert days(ask("2026-12-21", "2026-12-27")) == [21, 22, 23, 24]


def test_the_series_used_longest_ago_goes_first(broker, monkeypatch):
    monkeypatch.setattr(store, "KEEP_SERIES", 2)
    for minute, symbol in enumerate(("SBIN", "INFY", "TCS")):
        at(monkeypatch, datetime(2026, 12, 28, 11, minute))
        ask("2026-12-21", "2026-12-27", symbol=symbol)

    kept = [
        symbol
        for symbol in ("SBIN", "INFY", "TCS")
        if store.read(store.Series("kotak", "NSE", symbol, "5m")) is not None
    ]
    assert kept == ["INFY", "TCS"]


def test_rows_come_back_as_the_broker_sent_them(broker):
    first = ask("2026-12-21", "2026-12-27")[1]["data"][0]
    second = ask("2026-12-21", "2026-12-27")[1]["data"][0]

    assert second == candle(date(2026, 12, 21))
    assert {name: type(value) for name, value in second.items()} == {
        name: type(value) for name, value in first.items()
    }
