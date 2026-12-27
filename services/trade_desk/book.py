"""A managed trade and a day's counts, to and from what the database stores. No I/O."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict
from datetime import datetime
from typing import Any

from services.risk import PositionRisk, Side, TrailMode
from services.risk.day_limits import DayEnd, DayLimits, DayState
from services.trade_setups.manage import Buys, Levels, Trade


def clock(kind: str, now: datetime) -> float:
    """The time a setup counts in: minutes, or days for a swing setup, as in its past tests."""
    if kind == "swing":
        return float(now.toordinal())
    return now.toordinal() * 1440 + now.hour * 60 + now.minute + now.second / 60


def trade_to_dict(trade: Trade, levels: Levels) -> dict[str, Any]:
    risk = asdict(trade.risk)
    risk["side"], risk["trail_mode"] = trade.risk.side.value, trade.risk.trail_mode.value
    return {
        "risk": risk,
        "quantity": trade.quantity,
        "opened_at": trade.opened_at,
        "parts": [list(part) for part in trade.parts],
        "levels": asdict(levels),
        "buys": None if trade.buys is None else asdict(trade.buys),
    }


def trade_from_dict(stored: Mapping[str, Any]) -> tuple[Trade, Levels]:
    risk = dict(stored["risk"])
    risk["side"], risk["trail_mode"] = Side(risk["side"]), TrailMode(risk["trail_mode"])
    buys = stored.get("buys")
    trade = Trade(
        symbol=str(risk["identifier"]),
        risk=PositionRisk(**risk),
        quantity=int(stored["quantity"]),
        opened_at=float(stored["opened_at"]),
        parts=[(float(level), int(shares)) for level, shares in stored["parts"]],
        buys=None if buys is None else Buys(**buys),
    )
    return trade, Levels(**stored["levels"])


def state_to_dict(state: DayState) -> dict[str, Any]:
    stored = asdict(state)
    stored["ended"] = None if state.ended is None else state.ended.value
    return stored


def state_from_dict(stored: Mapping[str, Any]) -> DayState:
    ended = stored.get("ended")
    return DayState(**{**stored, "ended": None if ended is None else DayEnd(ended)})


def limits_from_dict(stored: Mapping[str, Any]) -> DayLimits:
    return DayLimits(**stored)


__all__ = [
    "clock",
    "limits_from_dict",
    "state_from_dict",
    "state_to_dict",
    "trade_from_dict",
    "trade_to_dict",
]
