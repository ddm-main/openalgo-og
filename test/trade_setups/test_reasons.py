"""The one line that says why a setup traded, and the order signals are taken in."""

from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pytest

from services.risk import Side
from services.stock_filter.clock import IST
from services.trade_setups import past_candles, reasons, simulate
from services.trade_setups.settings import RULES, rule_with, starting_setup

START = datetime(2026, 12, 24, 9, 15, tzinfo=IST)


def candles(closes, volumes=None, minutes=5):
    volumes = volumes or [100] * len(closes)
    rows = [
        {
            "timestamp": int((START + timedelta(minutes=minutes * at)).timestamp()),
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": volume,
        }
        for at, (close, volume) in enumerate(zip(closes, volumes, strict=True))
    ]
    return past_candles.clean(rows, minutes)


def entry_of(trigger, *confirmations, candle="5m"):
    entry = starting_setup("average_cross")["entry"]
    entry["candle"] = candle
    entry["trigger"] = trigger
    entry["confirmations"] = [{**each, "candle": candle} for each in confirmations]
    return entry


def test_an_opening_range_buy_names_the_rule_the_confirmation_and_the_volume():
    rising = [100 + at * 0.1 for at in range(25)]
    prices = candles(rising, [100] * 24 + [210])
    entry = entry_of(rule_with("opening_range"), rule_with("supertrend"))
    assert reasons.why(entry, prices, 24, Side.BUY) == (
        "it closed above the high of the first 15 minutes, with Supertrend up "
        "and volume 2.1 times usual"
    )


def test_a_confirmation_that_did_not_agree_is_not_named():
    prices = candles([100 + at * 0.1 for at in range(25)])
    entry = entry_of(rule_with("opening_range"), rule_with("supertrend"))
    said = reasons.why(entry, prices, 24, Side.SELL)
    assert said.startswith("it closed below the low of the first 15 minutes")
    assert "Supertrend" not in said


def test_volume_is_left_out_when_there_are_too_few_candles():
    prices = candles([100, 101, 102, 103])
    assert reasons.why(entry_of(rule_with("vwap")), prices, 3, Side.BUY) == "it crossed above VWAP"


def test_quiet_trading_is_not_given_as_a_reason():
    prices = candles([100 + at * 0.1 for at in range(25)], [100] * 24 + [40])
    said = reasons.why(entry_of(rule_with("vwap")), prices, 24, Side.BUY)
    assert "volume" not in said


def test_volume_is_read_on_the_setups_own_candles():
    # Ninety 5-minute candles make thirty of 15 minutes; the last three traded double.
    prices = candles([100.0] * 72, [100] * 69 + [200] * 3)
    said = reasons.why(entry_of(rule_with("vwap"), candle="15m"), prices, 71, Side.BUY)
    assert said == "it crossed above VWAP, with volume 2.0 times usual"


def test_a_stock_without_usual_volume_has_no_figure():
    times = reasons.usual_volume_times(candles([100.0] * 22, [0] * 21 + [50]))
    assert np.isnan(times).all()


@pytest.mark.parametrize("rule", list(RULES))
@pytest.mark.parametrize("up", [True, False])
def test_every_rule_has_words(rule, up):
    values = rule_with(rule)["values"]
    assert reasons._AGREES[rule](values, up)
    if RULES[rule].trigger:
        assert reasons._BEGAN[rule](values, up) != reasons._BEGAN[rule](values, not up)


def walked(first, busy, moved):
    """Two stocks signal on one candle, and only one trade may be open."""
    import dataclasses

    setup = starting_setup("average_cross")
    setup["entry"]["near_limit_pct"] = 0
    setup["entry"].update(most_run_pct=0, most_late_pct=0, first=first)
    setup["limits"]["open"].update(on=True, count=1)
    stocks = {}
    for symbol in ("AAA", "BBB"):
        prices = candles([100.0] * 30)
        blank = np.zeros(30, dtype=bool)
        buy = blank.copy()
        buy[25] = True
        stocks[symbol] = dataclasses.replace(
            simulate.prepare(setup, prices),
            buy=buy,
            sell=blank,
            against_buy=blank,
            busy=np.full(30, busy[symbol]),
            last_close=np.full(30, 100 / (1 + moved[symbol])),
        )
    walk = simulate.Walk(setup, stocks, lambda _action, _value: 0.0, 0)
    day = (START.date() - datetime(1970, 1, 1).date()).days
    walk.day(day, [simulate.Watched(symbol, "both", 0) for symbol in stocks])
    return [trade["symbol"] for trade in walk.trades]


@pytest.mark.parametrize(
    ("first", "taken"), [("volume", ["BBB"]), ("move", ["AAA"]), ("list", ["AAA"])]
)
def test_the_chosen_signal_goes_first(first, taken):
    busy = {"AAA": 1.0, "BBB": 3.0}
    assert walked(first, busy, {"AAA": 0.03, "BBB": 0.01}) == taken


def test_unknown_volume_goes_last():
    assert walked("volume", {"AAA": np.nan, "BBB": 0.5}, {"AAA": 0, "BBB": 0}) == ["BBB"]
