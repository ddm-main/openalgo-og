"""How good a signal looks, from 0 to 100, worked out from its candles alone. No I/O.

Four things count: the larger trend, how busy the candle is, how far the price has already run, and
whether it is on the right side of the day's average price. One that is not known, such as the
volume of an index, is left out and the others count for more. The score only ranks signals and
turns weak ones away; it is no promise of a profit.
"""

from __future__ import annotations

import numpy as np

from services.trade_setups import rules
from services.trade_setups.rules import Candles, Floats

#: What each part can add.
TREND, VOLUME, ROOM, DAY = 30.0, 25.0, 25.0, 20.0

_SLOW = 50
#: Candles over which the slow average must have moved.
_MOVED_OVER = 10
_NEAR = 20
_ATR = 14
#: Times the usual volume that earns the whole part. The usual volume itself earns nothing.
_BUSY = 2.0
#: Distance from the near average, in ATR: all of the part up to the first, none from the second.
_CLOSE, _FAR = 1.0, 4.0


def _trend(candles: Candles, sign: int) -> Floats:
    slow = rules.average("ema", candles.close, _SLOW)
    before = np.full(len(slow), np.nan)
    before[_MOVED_OVER:] = slow[:-_MOVED_OVER]
    beyond, moving = (candles.close - slow) * sign > 0, (slow - before) * sign > 0
    return np.where(np.isnan(before), np.nan, (beyond.astype(float) + moving) / 2)


def _room(candles: Candles, sign: int) -> Floats:
    near = rules.average("ema", candles.close, _NEAR)
    usual = rules.atr(candles, _ATR)
    ran = np.divide(
        (candles.close - near) * sign, usual, out=np.full(len(near), np.nan), where=usual > 0
    )
    return np.clip((_FAR - ran) / (_FAR - _CLOSE), 0, 1)


def _day(candles: Candles, sign: int) -> Floats:
    line = rules.vwap(candles)
    return np.where(np.isnan(line), np.nan, ((candles.close - line) * sign > 0).astype(float))


def _whole(parts: list[tuple[float, Floats]]) -> Floats:
    earned = sum(weight * np.nan_to_num(part) for weight, part in parts)
    possible = sum(weight * ~np.isnan(part) for weight, part in parts)
    score = np.divide(
        100 * np.asarray(earned),
        possible,
        out=np.full(len(parts[0][1]), np.nan),
        where=np.asarray(possible) > 0,
    )
    return np.round(score)


def scores(candles: Candles, busy: Floats) -> tuple[Floats, Floats]:
    """The score of a buy and of a sell at every candle, blank where nothing is known yet.

    Args:
        candles: The candles the strategy trades on.
        busy: How many times its usual volume each of them traded.
    """
    if len(candles) <= _SLOW + _MOVED_OVER:
        blank = np.full(len(candles), np.nan)
        return blank, blank.copy()
    volume = np.clip(busy - 1, 0, _BUSY - 1) / (_BUSY - 1)
    trends = {sign: _trend(candles, sign) for sign in (1, -1)}
    buy, sell = (
        _whole(
            [
                (TREND, trends[sign]),
                (VOLUME, volume),
                (ROOM, _room(candles, sign)),
                (DAY, _day(candles, sign)),
            ]
        )
        for sign in (1, -1)
    )
    # Without the larger trend the rest says too little.
    buy[np.isnan(trends[1])] = np.nan
    sell[np.isnan(trends[-1])] = np.nan
    return buy, sell
