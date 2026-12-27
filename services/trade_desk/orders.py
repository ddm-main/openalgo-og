"""Sends an order for a trade once, and learns what became of it.

An order is written down before it is sent. If OpenAlgo stops in between, the
next start finds it marked as sending and never sends it again.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from database import trade_desk_db as store
from services.strategy_module import order_dispatch
from services.strategy_module.order_dispatch import BrokerBinding
from utils.httpx_client import UNANSWERED_ORDER_MESSAGE
from utils.logging import get_logger

logger = get_logger(__name__)

#: Errors after which the order may still be at the broker.
_MAY_HAVE_ARRIVED = (
    UNANSWERED_ORDER_MESSAGE,
    "Live order placement failed",
    "Sandbox order placement failed",
)

#: How long a filled order may go without a fill price before the last price is used.
_PRICE_WAIT_SECONDS = 30


@dataclass(frozen=True, slots=True)
class Account:
    """Where a run's orders go. Fixed when the run starts."""

    mode: str
    api_key: str
    binding: BrokerBinding | None


@dataclass(frozen=True, slots=True)
class Order:
    """An order to send for a trade."""

    kind: str
    action: str
    quantity: int
    reason: str = ""
    pricetype: str = "MARKET"
    price: float = 0.0
    trigger: float = 0.0
    cancel_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Sent:
    """How sending went. ``unknown`` is an order that may or may not have arrived."""

    ok: bool
    unknown: bool = False
    problem: str = ""


def send(trade: Mapping[str, Any], order: Order, account: Account, now: datetime) -> Sent:
    """Send one order and record what the broker or the Sandbox said."""
    order_id = store.add_order(
        {
            "trade_id": trade["id"],
            "kind": order.kind,
            "reason": order.reason,
            "action": order.action,
            "quantity": order.quantity,
            "pricetype": order.pricetype,
            "price": order.trigger or order.price,
            "cancel_at": order.cancel_at,
            "sent_at": now,
        }
    )
    payload = order_dispatch.build_order(
        symbol=trade["symbol"],
        exchange=trade["exchange"],
        action=order.action,
        quantity=order.quantity,
        product=trade["product"],
        strategy_name="Trade strategy",
        pricetype=order.pricetype,
        price=order.price,
        trigger_price=order.trigger,
    )
    result = order_dispatch.dispatch_order(
        mode=account.mode, api_key=account.api_key, order=payload, binding=account.binding
    )
    if result.ok and result.broker_order_id:
        store.change_order(order_id, status="working", broker_order_id=str(result.broker_order_id))
        return Sent(True)
    problem = result.error or "The order was not accepted."
    # No answer, or an answer without an order number, does not say the order was not placed.
    unknown = result.ok or problem in _MAY_HAVE_ARRIVED
    store.change_order(order_id, status="unknown" if unknown else "refused", note=problem[:500])
    return Sent(False, unknown, problem)


@dataclass(frozen=True, slots=True)
class Outcome:
    """What an order has done so far. ``status`` is working, filled, cancelled or refused."""

    status: str
    filled: int
    average: float | None
    problem: str = ""


def _number(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def look_up(order: Mapping[str, Any], account: Account, now: datetime) -> Outcome | None:
    """Ask what became of an order; None when it cannot be known now."""
    found = order_dispatch.fetch_order_status(
        mode=account.mode,
        api_key=account.api_key,
        broker_order_id=order["broker_order_id"],
        binding=account.binding,
    )
    if not found.ok or found.order is None:
        return None
    row = found.order
    status = str(row.get("order_status") or "").strip().lower()
    average = _number(row.get("average_price")) or None
    filled = int(_number(row.get("filled_quantity")))
    if status in ("complete", "completed", "filled", "executed"):
        if average is None and (now - order["sent_at"]).total_seconds() < _PRICE_WAIT_SECONDS:
            return None
        return Outcome("filled", order["quantity"], average)
    if status in ("rejected", "cancelled", "canceled"):
        words = str(row.get("rejection_reason") or "")
        return Outcome("refused" if status == "rejected" else "cancelled", filled, average, words)
    return Outcome("working", filled, average)


def cancel(order: Mapping[str, Any], account: Account) -> bool:
    """Ask for an order to be cancelled. True when the request was accepted, not when it is done."""
    return order_dispatch.cancel_order(
        mode=account.mode,
        api_key=account.api_key,
        broker_order_id=order["broker_order_id"],
        binding=account.binding,
    ).ok
