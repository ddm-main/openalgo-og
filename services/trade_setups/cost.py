"""What a setup's trades cost to make, worked out by the same charges the Sandbox takes."""

from __future__ import annotations

import copy
import math
from typing import Any, TypedDict

from services.risk import Side
from services.trade_setups import simulate
from services.trade_setups.manage import (
    Levels,
    NoTrade,
    charges_share,
    open_lots,
    open_trade,
    worth_its_charges,
)
from services.trade_setups.settings import SetupError, parse_setup, risk_of

_SEGMENTS = {"stock": "equity_intraday", "swing": "equity_delivery", "option": "fno_options"}
#: A stop loss read from the day's prices is not known before the day, so this stands in for it.
_TYPICAL_STOP_PCT = {"stock": 1.0, "swing": 5.0, "option": 20.0}
#: Charges above this percentage of what the target makes are worth a warning.
_LARGE = 25
_MOST_PRICE = 1_000_000
_MOST_LOT = 100_000
_WHY_NOT = {
    NoTrade.TOO_SMALL: "is too costly for the money or the risk you set, so it would not be traded",
    NoTrade.TOO_LITTLE: "would make a trade smaller than the smallest you set, so it would be skipped",
    NoTrade.CHARGES: "would pay more in charges than you accept, so it would be skipped",
    NoTrade.NO_STOP: "leaves no room for this stop loss, so it would not be traded",
}


class Cost(TypedDict):
    """One example trade of a setup, in rupees."""

    #: Why there would be no trade at this price; the figures are then all zero.
    refused: str | None
    quantity: int
    value: float
    #: What it loses at the stop loss, before charges.
    at_risk: float
    #: The loss the setup asks for, or None when the quantity does not come from it.
    risk_set: float | None
    #: Whether the most money in one stock made the trade smaller than the risk set.
    held_back: bool
    charges: float
    #: What it makes at the target, before charges; None without a target.
    target: float | None
    #: Charges as a percentage of the target, or of the loss when there is no target.
    charges_pct: float
    large: bool
    #: The stop loss distance used when the real one is only known on the day.
    assumed_stop_pct: float | None


def charges(kind: str) -> simulate.ChargeFor:
    """Intraday share, delivery or option charges under the trader's saved brokerage plan, read once."""
    from decimal import Decimal

    from sandbox.charge_manager import brokerage_plan
    from sandbox.charges import compute_charges

    segment = _SEGMENTS[kind]
    exchange = "NFO" if kind == "option" else "NSE"
    _enabled, flat, percent = brokerage_plan(segment)

    def charge_for(action: str, value: float) -> float:
        note = compute_charges(
            segment, exchange, action, Decimal(str(round(value, 2))), flat, percent
        )
        return float(note.total)

    return charge_for


def _stop_distance(stop: dict[str, Any], price: float) -> float:
    return float(price * stop["value"] / 100 if stop["type"] == "percent" else stop["value"])


def estimate(
    kind: str, setup: dict[str, Any], price: float, lot: int, charge_for: simulate.ChargeFor
) -> Cost:
    """What one buy at a price would put in, risk, make and pay.

    The charges are those of ``manage.charges_share``, which a running strategy judges by.
    """
    setup, assumed = copy.deepcopy(setup), None
    stop = setup["exits"]["stop"]
    if stop["type"] not in ("percent", "points"):
        assumed = _TYPICAL_STOP_PCT[kind]
        stop.update(type="percent", value=assumed)
    if kind == "option":
        trade = open_lots(setup, "", Side.BUY, price, 0, Levels(), lot)
    else:
        free = float(setup["quantity"]["capital"])
        trade = open_trade(setup, "", Side.BUY, price, 0, Levels(), free)
    trade = worth_its_charges(setup, trade, charge_for)
    risk_set = risk_of(setup["quantity"])
    if isinstance(trade, NoTrade):
        thing = "An option" if kind == "option" else "A share"
        return Cost(
            refused=f"{thing} at this price {_WHY_NOT[trade]}.",
            quantity=0,
            value=0,
            at_risk=0,
            risk_set=risk_set,
            held_back=False,
            charges=0,
            target=None,
            charges_pct=0,
            large=False,
            assumed_stop_pct=assumed,
        )
    value = trade.quantity * price
    distance = _stop_distance(stop, price)
    at_risk = distance * trade.quantity
    paid, share = charges_share(trade, charge_for)
    level = trade.risk.target_price
    target = None if level is None else (level - price) * trade.quantity
    return Cost(
        refused=None,
        quantity=trade.quantity,
        value=value,
        at_risk=at_risk,
        risk_set=risk_set,
        held_back=kind != "option"
        and risk_set is not None
        and trade.quantity < math.floor(risk_set / distance + 1e-9),
        charges=paid,
        target=target,
        charges_pct=share,
        large=share > _LARGE,
        assumed_stop_pct=assumed,
    )


def parse_cost(payload: dict[str, Any], kind: str) -> tuple[dict[str, Any], float, int]:
    """The setup, the example price and the lot size of a request for a cost."""
    price, lot = payload.get("price"), payload.get("lot", 1)
    if (
        isinstance(price, bool)
        or not isinstance(price, (int, float))
        or not math.isfinite(price)
        or not 0 < price <= _MOST_PRICE
    ):
        raise SetupError("Enter an example price above 0.")
    if isinstance(lot, bool) or not isinstance(lot, int) or not 0 < lot <= _MOST_LOT:
        raise SetupError("Enter the lot size as a whole number above 0.")
    return parse_setup(payload.get("config"), kind), float(price), lot
