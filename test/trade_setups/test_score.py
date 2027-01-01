"""The score of a signal: what earns it, what it turns away, and the order it gives."""

from __future__ import annotations

import math

import numpy as np
import pytest
from test_trade_rules import plain_setup

from services.risk import Side
from services.trade_setups import manage, score
from services.trade_setups.manage import Levels
from services.trade_setups.rules import Candles
from services.trade_setups.settings import complete, starting_setup
from services.trade_setups.today import Today, refused_by_day

COUNT = 75


def moving(step: float, *, volume: float = 1000.0) -> Candles:
    """One day of 5-minute candles whose price moves by the same step each time."""
    close = np.linspace(1000, 1000 + step * (COUNT - 1), COUNT, dtype=np.float64)
    # 9:15 IST, as seconds since 1970.
    begun = 20_000 * 86_400 + 555 * 60 - 19_800
    return Candles(
        minutes=5,
        time=begun + 300 * np.arange(COUNT),
        open=close - step,
        high=close + 1,
        low=close - 1,
        close=close,
        volume=np.full(COUNT, volume),
    )


def last(candles: Candles, busy: float) -> tuple[float, float]:
    buy, sell = score.scores(candles, np.full(COUNT, busy))
    return float(buy[-1]), float(sell[-1])


def test_a_rise_scores_for_a_buy_and_against_a_sell() -> None:
    buy, sell = last(moving(0.05), 2.0)
    assert buy == 100
    # A sell keeps only its volume and the room left.
    assert sell == 50
    assert last(moving(-0.05), 2.0) == (50, 100)


def test_usual_volume_earns_nothing_and_half_more_earns_half() -> None:
    assert last(moving(0.05), 1.0)[0] == 75
    assert last(moving(0.05), 1.5)[0] == 88
    assert last(moving(0.05), 9.0)[0] == 100


def test_a_price_that_has_run_far_scores_less() -> None:
    near, far = moving(0.05), moving(0.05)
    far.close[-1] += 20
    assert last(far, 2.0)[0] == 75 < last(near, 2.0)[0]


def test_an_index_without_volume_is_scored_on_the_rest() -> None:
    assert last(moving(0.05, volume=0), math.nan)[0] == 100


def test_too_few_candles_have_no_score() -> None:
    candles = moving(0.05)
    buy, _sell = score.scores(candles, np.full(COUNT, 2.0))
    assert math.isnan(buy[5])
    assert not math.isnan(buy[-1])


def test_nothing_later_changes_a_score() -> None:
    whole, short = moving(0.05), moving(0.05)
    whole.close[-1] += 50
    first, second = (score.scores(each, np.full(COUNT, 1.5))[0][:-1] for each in (whole, short))
    np.testing.assert_array_equal(first, second)


def test_a_weak_or_unknown_score_is_refused_when_asked() -> None:
    entry = plain_setup(least_score=60)["entry"]
    assert refused_by_day(entry, Side.BUY, 101, Today(100, scores=(60, 20))) is None
    assert refused_by_day(entry, Side.SELL, 101, Today(100, scores=(60, 20))) == "low_score"
    assert refused_by_day(entry, Side.BUY, 101, Today(100)) == "low_score"
    entry["least_score"] = 0
    assert refused_by_day(entry, Side.BUY, 101, Today(100)) is None


@pytest.mark.parametrize(
    ("most", "side", "atr", "expected"),
    [
        (4, Side.BUY, 1.0, 98.0),
        (4, Side.BUY, 5.0, 96.0),
        (4, Side.SELL, 5.0, 104.0),
        (0, Side.BUY, 5.0, 90.0),
    ],
)
def test_an_atr_stop_is_never_further_than_its_limit(
    most: float, side: Side, atr: float, expected: float
) -> None:
    stop = {"type": "atr", "value": 2, "atr_length": 14, "most_pct": most}
    assert manage.stop_price(stop, side, 100.0, Levels(atr=atr)) == pytest.approx(expected)


@pytest.mark.parametrize("kind", ["stock", "option", "swing"])
def test_a_strategy_saved_before_takes_every_signal_as_it_did(kind: str) -> None:
    saved = starting_setup("average_cross", kind)
    del saved["entry"]["least_score"], saved["exits"]["stop"]["most_pct"]
    filled = complete(saved, kind)
    assert filled["entry"]["least_score"] == 0
