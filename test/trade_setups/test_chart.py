"""What a setup's chart shows: its lines, its signals, and the price its next signal needs."""

from __future__ import annotations

import numpy as np
import pytest

from services.risk import Side
from services.trade_setups import chart, rules
from services.trade_setups.prepared import prepare
from services.trade_setups.rules import Candles
from services.trade_setups.settings import FORMS, RULES, parse_setup, rule_with, starting_setup

OPEN = 20_000 * 86_400 - 19_800 + 555 * 60


def candles(closes: list[float]) -> Candles:
    close = np.array(closes, dtype=float)
    start = np.concatenate([close[:1], close[:-1]])
    return Candles(
        time=OPEN + 300 * np.arange(len(close)),
        open=start,
        high=np.maximum(start, close) + 0.1,
        low=np.minimum(start, close) - 0.1,
        close=close,
        volume=np.full(len(close), 100.0),
        minutes=5,
    )


def crossing(fast: int = 3, slow: int = 8) -> dict:
    setup = starting_setup("average_cross")
    setup["entry"]["trigger"]["values"].update(fast=fast, slow=slow)
    setup["entry"]["confirmations"] = []
    return parse_setup(setup)


@pytest.mark.parametrize(("side", "step"), [(Side.BUY, -0.2), (Side.SELL, 0.2)])
def test_the_next_price_is_the_first_that_would_signal(side, step):
    before = candles([100 + step * at for at in range(30)])
    trigger = crossing()["entry"]["trigger"]
    price = chart.next_price(trigger, before, side)
    assert price is not None
    way = 1 if side is Side.BUY else -1

    def signals_at(close: float) -> bool:
        signal = rules.judge(trigger, candles([*before.close.tolist(), close]))
        return bool((signal.turns_up if side is Side.BUY else signal.turns_down)[-1])

    assert signals_at(price + way * 0.05)
    assert not signals_at(price - way * 0.05)


def test_no_next_price_while_the_averages_have_already_crossed():
    rising = candles([100 + 0.2 * at for at in range(30)])
    assert chart.next_price(crossing()["entry"]["trigger"], rising, Side.BUY) is None


def test_a_signal_is_told_at_the_candle_it_came_with_its_reason():
    closes = [100 - 0.2 * at for at in range(20)] + [96.2 + 0.5 * at for at in range(1, 11)]
    setup, drawn = crossing(), candles(closes)
    prepared = prepare(setup, drawn)
    (seen,) = chart.signals(setup, prepared, 15)
    assert (seen.side, seen.crossed) == (Side.BUY, False)
    assert seen.price == closes[seen.index]
    assert "3 EMA crossed above the 8 EMA" in seen.why
    assert chart.signals(setup, prepared, seen.index + 1) == []


def test_each_rule_has_its_lines_and_what_it_needs():
    drawn = candles([100 + np.sin(at / 5) for at in range(150)])
    asked = [key for key in RULES if key not in FORMS["stock"].without_rules]
    assert len(asked) > 10
    for key in asked:
        found = chart.lines_of(rule_with(key), drawn)
        assert found or key == "strong_candle", key
        assert all(len(line.values) == len(drawn) for line in found), key
        entry = {
            "trigger": rule_with("average_cross"),
            "confirmations": [{**rule_with(key), "candle": "5m"}],
        }
        rule = chart.conditions(entry, drawn)[1]
        assert rule["buy"]["needs"], key
        assert rule["sell"]["needs"], key


def test_the_lines_are_the_ones_the_signals_use():
    setup, drawn = crossing(), candles([100 + np.sin(at / 5) for at in range(60)])
    found = {line.label: line for line in chart.lines(setup, drawn, prepare(setup, drawn))}
    assert np.array_equal(
        found["EMA 8"].values, rules.average("ema", drawn.close, 8), equal_nan=True
    )
    assert found["EMA 8"].pane == "price"
