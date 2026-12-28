"""The morning look at every position held: exit or keep, by the trader's own rules."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from database import trade_desk_db as store
from services.risk import Side
from services.stock_filter import scan
from services.stock_filter.clock import stored
from services.strategy_module.order_dispatch import resolve_session
from services.trade_desk import book, carrying, settings
from services.trade_desk.context import judged
from services.trade_setups import past_candles
from utils.logging import get_logger

logger = get_logger(__name__)

#: Positions looked at. A broker gives about one stock's candles a second.
MOST = 60
_STOCK_EXCHANGES = ("NSE", "BSE")


def _positions(mode: str, api_key: str) -> list[dict[str, Any]] | None:
    """Every position and holding in a mode, or None when they cannot be read."""
    original = {"apikey": api_key}
    if mode == "sandbox":
        from services.sandbox_service import sandbox_get_holdings, sandbox_get_positions

        ok, positions, _code = sandbox_get_positions(api_key, original)
        kept_ok, kept, _code = sandbox_get_holdings(api_key, original)
    else:
        from services.holdings_service import get_holdings_with_auth
        from services.positionbook_service import get_positionbook_with_auth

        token, broker, _account, error = resolve_session(api_key)
        if error or token is None or broker is None:
            return None
        ok, positions, _code = get_positionbook_with_auth(token, broker)
        kept_ok, kept, _code = get_holdings_with_auth(token, broker)
    if not ok or not kept_ok:
        return None
    holdings = kept.get("data") or []
    if isinstance(holdings, dict):
        holdings = holdings.get("holdings") or []
    rows = [*(positions.get("data") or []), *({"product": "CNC", **row} for row in holdings)]
    return [row for row in rows if float(row.get("quantity") or 0) != 0]


def _own_exit(trade: Mapping[str, Any], price: float | None, now: datetime) -> str | None:
    """Why one of the desk's own trades should close, by the rules it was opened with."""
    square_off = "square_off" in trade["config"]["times"]
    if square_off and trade["opened_at"] is not None and trade["opened_at"].date() < now.date():
        return "It is an intraday trade left from an earlier day."
    if price is None or not trade["state"]:
        return None
    managed, _levels = book.trade_from_dict(trade["state"])
    sign = 1 if managed.risk.side is Side.BUY else -1
    if managed.stop is not None and (price - managed.stop) * sign <= 0:
        return "The price is past its stop loss."
    target = managed.risk.target_price
    if target is not None and (price - target) * sign >= 0:
        return "The price has reached its target."
    return None


class _Review:
    def __init__(self, user_id: str, api_key: str, now: datetime) -> None:
        self.now = now
        self.api_key = api_key
        self.trades = [row for row in store.active_trades(user_id) if row["held"]]

    def rows(self, mode: str) -> list[dict[str, Any]] | None:
        held = _positions(mode, self.api_key)
        if held is None:
            return None
        return [self._judge(mode, row) for row in held[:MOST]]

    def _judge(self, mode: str, position: Mapping[str, Any]) -> dict[str, Any]:
        symbol, exchange = str(position.get("symbol")), str(position.get("exchange"))
        product, quantity = str(position.get("product")), int(float(position["quantity"]))
        price = float(position.get("ltp") or 0) or None
        own = next(
            (
                row
                for row in self.trades
                if (row["symbol"], row["exchange"], row["product"], row["mode"])
                == (symbol, exchange, product, mode)
            ),
            None,
        )
        judged_price = price if own is None or judged(own) == (symbol, exchange) else None
        reason = None if own is None else _own_exit(own, judged_price, self.now)
        advice = "exit" if reason else "keep"
        if reason is None and exchange in _STOCK_EXCHANGES:
            up = carrying.daily_up(symbol, exchange, self.now, self.api_key)
            if up is None:
                advice, reason = "unknown", "Its daily prices could not be read."
            elif up != (quantity > 0):
                advice, reason = "exit", "The daily Supertrend is against it."
            else:
                reason = "The daily Supertrend is with it."
        elif reason is None and own is None:
            advice, reason = "unknown", "Only stocks and this section's own trades are judged."
        return {
            "mode": mode,
            "symbol": symbol,
            "exchange": exchange,
            "product": product,
            "quantity": quantity,
            "average": float(position.get("average_price") or 0) or None,
            "price": price,
            "advice": advice,
            "reason": reason or "Its stop loss and target have not been reached.",
            "trade_id": None if own is None else own["id"],
        }


def run_review(user_id: str, now: datetime) -> None:
    """Look at every position and save what the rules say. Nothing is sold here."""
    review = _Review(user_id, scan.api_key_for(user_id), now)
    before = store.get_review(user_id)
    rows, unread = [], []
    for mode in ("sandbox", "live"):
        try:
            found = review.rows(mode)
        except past_candles.CandlesUnavailable:
            found = None
        if found is None:
            unread.append(mode)
        else:
            rows += found
    store.save_review(user_id, stored(now), {"rows": rows, "unread": unread})
    if settings.load(user_id)["review_exit"]:
        for row in rows:
            if row["advice"] == "exit" and row["trade_id"] is not None:
                store.ask_change(user_id, row["trade_id"], close_asked=True)
    if before is not None and before["at"].date() == now.date() and unread:
        # It is looked at again until it can be read, and saying so each time helps nobody.
        if before["result"]["unread"] == unread:
            return
    leave = sum(1 for row in rows if row["advice"] == "exit")
    could_not = " and ".join(mode.capitalize() for mode in unread)
    store.add_event(
        user_id,
        None,
        "info",
        f"Morning review: {len(rows)} positions looked at, {leave} to exit by your rules."
        + (f" {could_not} positions could not be read. Log in to your broker." if unread else ""),
        stored(now),
    )
