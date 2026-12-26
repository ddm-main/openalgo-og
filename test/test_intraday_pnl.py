"""The day's P&L stays right through partial exits, reversals and carried positions."""

import inspect
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from flask import Flask, session

from blueprints import pnltracker
from services import positionbook_service
from services.intraday_pnl import NOTHING_CARRIED, Carried, Fill, carried_in, pnl_curve

OPEN = datetime(2026, 12, 8, 9, 15, tzinfo=ZoneInfo("Asia/Kolkata"))


def _at(minute, second=0):
    return OPEN + timedelta(minutes=minute, seconds=second)


def _prices(*closes):
    return pd.Series([float(c) for c in closes], index=[_at(i) for i in range(len(closes))])


def test_the_open_half_keeps_its_own_pnl_after_a_partial_exit():
    fills = [Fill(_at(0), 100, 100), Fill(_at(1), -50, 110)]
    assert list(pnl_curve(_prices(100, 110, 120), fills)) == [0, 1000, 1500]


def test_an_exit_larger_than_the_position_opens_the_other_side():
    fills = [Fill(_at(0), 100, 100), Fill(_at(1), -150, 110)]
    # 1000 made on the long, then 50 short from 110 to 105.
    assert list(pnl_curve(_prices(100, 110, 105), fills)) == [0, 1000, 1250]


def test_a_round_trip_inside_one_minute_keeps_its_result():
    fills = [Fill(_at(0, 5), 10, 100), Fill(_at(0, 40), -10, 103)]
    assert list(pnl_curve(_prices(100, 101, 90), fills)) == [0, 30, 30]


def test_a_fill_after_the_last_candle_is_in_the_total():
    assert pnl_curve(_prices(100, 100), [Fill(_at(5), -10, 104)]).iloc[-1] == 40


def test_no_prices_give_no_curve():
    assert pnl_curve(pd.Series(dtype=float), [Fill(_at(0), 1, 1)]).empty


@pytest.mark.parametrize(
    "fills,quantity,average,expected",
    [
        ([Fill(None, 100, 50)], 100, 50, NOTHING_CARRIED),
        ([Fill(None, -40, 120)], 60, 100, Carried(100, 100)),
        # 100 at 100 carried, 100 more at 110: the broker now shows an average of 105.
        ([Fill(None, 100, 110)], 200, 105, Carried(100, 100)),
        ([Fill(None, 40, 80)], -60, 100, Carried(-100, 100)),
        ([Fill(None, -100, 120)], 0, 0, NOTHING_CARRIED),
    ],
)
def test_the_carried_quantity_and_cost_are_worked_back(fills, quantity, average, expected):
    assert carried_in(fills, quantity, average) == expected


@pytest.fixture
def current_mtm(monkeypatch):
    def run(trades, positions, closes):
        candles = [
            {"timestamp": int(_at(i).timestamp()), "close": close} for i, close in enumerate(closes)
        ]
        ok = {"status": "success"}
        monkeypatch.setattr(pnltracker, "get_auth_token", lambda user: "token")
        monkeypatch.setattr(pnltracker, "get_api_key_for_tradingview", lambda user: "key")
        monkeypatch.setattr(
            pnltracker, "get_tradebook", lambda **k: (True, {**ok, "data": trades}, 200)
        )
        monkeypatch.setattr(
            pnltracker, "get_history", lambda **k: (True, {**ok, "data": candles}, 200)
        )
        monkeypatch.setattr(pnltracker, "history_rate_limiter", SimpleNamespace(wait=lambda: None))
        monkeypatch.setattr(
            positionbook_service,
            "get_positionbook",
            lambda **k: (True, {**ok, "data": positions}, 200),
        )
        app = Flask(__name__)
        app.secret_key = "test"
        with app.test_request_context("/pnltracker/api/pnl", method="POST"):
            session.update(broker="kotak", user="tester")
            reply = inspect.unwrap(pnltracker.get_pnl_data)()
        return (reply[0] if isinstance(reply, tuple) else reply).get_json()["data"]["current_mtm"]

    return run


def _trade(action, quantity, price, minute, product="MIS"):
    return {
        "symbol": "SBIN",
        "exchange": "NSE",
        "product": product,
        "action": action,
        "quantity": quantity,
        "average_price": price,
        "timestamp": _at(minute).strftime("%Y-%m-%d %H:%M:%S"),
    }


def _position(quantity, average, product="MIS", pnl=0):
    return {
        "symbol": "SBIN",
        "exchange": "NSE",
        "product": product,
        "quantity": quantity,
        "average_price": average,
        "ltp": 120,
        "pnl": pnl,
    }


def test_the_page_total_is_right_after_a_partial_exit(current_mtm):
    trades = [_trade("BUY", 100, 100, 0), _trade("SELL", 50, 110, 1)]
    assert current_mtm(trades, [_position(50, 100)], [100, 110, 120]) == 1500


def test_a_partial_exit_of_a_carried_position_is_not_a_new_short(current_mtm):
    # 100 carried at 90: 40 sold at 110 makes 800, 60 left at 120 make 1800.
    trades = [_trade("SELL", 40, 110, 1, "NRML")]
    assert current_mtm(trades, [_position(60, 90, "NRML")], [100, 110, 120]) == 2600


def test_two_products_in_one_symbol_are_two_positions(current_mtm):
    # An MIS round trip makes 100. The carried NRML 10 at 100 makes 200.
    trades = [_trade("BUY", 10, 100, 0), _trade("SELL", 10, 110, 1)]
    positions = [_position(0, 0, pnl=100), _position(10, 100, "NRML")]
    assert current_mtm(trades, positions, [100, 110, 120]) == 300


def test_a_carried_position_closed_today_keeps_the_brokers_result(current_mtm):
    trades = [_trade("SELL", 10, 110, 1, "NRML")]
    assert current_mtm(trades, [_position(0, 0, "NRML", pnl=200)], [100, 110, 120]) == 200
