"""Prices, positions and contract details for running setups, from the broker or the Sandbox."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from services.strategy_module.order_dispatch import BrokerBinding, resolve_bound_auth
from utils.logging import get_logger

logger = get_logger(__name__)

Instrument = tuple[str, str]


@dataclass(frozen=True, slots=True)
class Price:
    """A live price. What the broker did not send is None, never zero."""

    last: float
    bid: float | None = None
    ask: float | None = None
    previous_close: float | None = None
    volume: float | None = None
    open_interest: float | None = None

    @property
    def spread_pct(self) -> float | None:
        """The gap between buyers and sellers, as a percent of the last price."""
        if self.bid is None or self.ask is None or self.ask < self.bid:
            return None
        return (self.ask - self.bid) / self.last * 100

    @property
    def change_up(self) -> bool | None:
        """Whether it is above its last close."""
        return None if self.previous_close is None else self.last > self.previous_close


def _positive(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _price(row: Mapping[str, Any]) -> Price | None:
    last = _positive(row.get("ltp"))
    if last is None:
        return None
    return Price(
        last,
        _positive(row.get("bid")),
        _positive(row.get("ask")),
        _positive(row.get("prev_close")),
        _positive(row.get("volume")),
        _positive(row.get("oi")),
    )


def prices(instruments: Iterable[Instrument], api_key: str) -> dict[Instrument, Price]:
    """Live prices. An instrument without one is left out."""
    from services.quotes_service import get_multiquotes, quote_rows

    wanted = sorted(set(instruments))
    if not wanted:
        return {}
    ok, response, code = get_multiquotes(
        [{"symbol": symbol, "exchange": exchange} for symbol, exchange in wanted], api_key=api_key
    )
    if not ok:
        logger.warning("No prices for running strategies (%s): %s", code, response.get("message"))
        return {}
    found = {key: _price(row) for key, row in quote_rows(response).items()}
    return {key: price for key, price in found.items() if price is not None}


def _count(rows: Any, product: str | None) -> Counter[Instrument]:
    held: Counter[Instrument] = Counter()
    for row in rows or []:
        if product is not None and str(row.get("product") or "").upper() != product:
            continue
        quantity = int(float(row.get("quantity") or 0))
        held[str(row.get("symbol") or ""), str(row.get("exchange") or "")] += quantity
    return held


def net_held(
    mode: str, product: str, api_key: str, binding: BrokerBinding | None
) -> Counter[Instrument] | None:
    """What the account holds in a product, sold short as below zero; None when it cannot be read.

    Shares bought for delivery move from positions to holdings, so both are counted.
    """
    original = {"apikey": api_key}
    delivery = product == "CNC"
    if mode == "sandbox":
        from services.sandbox_service import sandbox_get_holdings, sandbox_get_positions

        ok, positions, _code = sandbox_get_positions(api_key, original)
        kept_ok, kept, _code = (
            sandbox_get_holdings(api_key, original) if delivery else (True, {}, 200)
        )
    else:
        from services.holdings_service import get_holdings_with_auth
        from services.positionbook_service import get_positionbook_with_auth

        token, broker, error = resolve_bound_auth(api_key, binding)
        if error or token is None or broker is None:
            return None
        ok, positions, _code = get_positionbook_with_auth(token, broker)
        kept_ok, kept, _code = (
            get_holdings_with_auth(token, broker) if delivery else (True, {}, 200)
        )
    if not ok or not kept_ok:
        return None
    held = _count(positions.get("data"), product)
    rows = kept.get("data") or []
    held.update(_count(rows.get("holdings") if isinstance(rows, dict) else rows, None))
    return held


def contract(instrument: Instrument) -> tuple[float, int]:
    """An instrument's price step and lot size."""
    from database.symbol import SymToken, db_session

    symbol, exchange = instrument
    row = (
        db_session.query(SymToken.tick_size, SymToken.lotsize)
        .filter(SymToken.symbol == symbol, SymToken.exchange == exchange)
        .first()
    )
    step = _positive(row[0]) if row is not None else None
    return step or 0.05, int(row[1] or 1) if row is not None else 1


def to_step(price: float, step: float, *, up: bool) -> float:
    """A price an exchange accepts: a whole number of steps, rounded one way."""
    whole = Decimal(str(step))
    count = Decimal(str(round(price, 6))) / whole
    counted = math.ceil(count) if up else math.floor(count)
    return float(max(1, counted) * whole)


def charge(instrument: Instrument, product: str, action: str, value: float) -> float:
    """What one fill costs under the trader's saved brokerage plan."""
    from sandbox.charge_manager import brokerage_plan
    from sandbox.charges import classify_segment, compute_charges

    symbol, exchange = instrument
    segment = classify_segment(exchange, product, symbol)
    if segment is None:
        return 0.0
    _enabled, flat, percent = brokerage_plan(segment)
    note = compute_charges(segment, exchange, action, Decimal(str(round(value, 2))), flat, percent)
    return float(note.total)
