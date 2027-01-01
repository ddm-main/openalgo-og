"""Whether the AI check helps one strategy: trades with and without it, and what it refused."""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Any

from database import trade_desk_db as store
from services.stock_filter.clock import iso
from services.trade_desk.history import money

#: The newest answers a page lists.
_NEWEST = 20


def _tally(results: Collection[float]) -> dict[str, Any]:
    """How many of these there are, how many made money, and what they made after charges."""
    return {
        "trades": len(results),
        "wins": sum(net > 0 for net in results),
        "net": money(sum(results)),
    }


def results(user_id: str, setup_id: int, mode: str, now: datetime) -> dict[str, Any]:
    """What the AI check did for a strategy in one mode.

    Args:
        user_id: The trader.
        setup_id: The saved strategy.
        mode: ``sandbox`` or ``live``.
        now: The time in India, without a zone, as times are stored.
    """
    runs = {run_id for run_id, run in store.runs_of(user_id).items() if run[1] == setup_id}
    closed = [
        row
        for row in store.closed_between(user_id, datetime.min, now + timedelta(days=1))
        if row["run_id"] in runs and row["mode"] == mode and row["entry_price"] is not None
    ]
    net_of = [(bool(row["state"].get("ai")), row["gross"] - row["charges"]) for row in closed]
    said = [each for each in store.opinions_of(user_id, setup_id) if each["mode"] == mode]
    refused = [each for each in said if each["answer"] == "skip"]
    followed = [each["would_have_made"] for each in refused if each["would_have_made"] is not None]
    return {
        "checked": _tally([net for asked, net in net_of if asked]),
        "unchecked": _tally([net for asked, net in net_of if not asked]),
        "refused": {"count": len(refused), **_tally(followed)},
        "unanswered": sum(each["answer"] == "none" for each in said),
        "newest": [
            {
                "id": each["id"],
                "at": iso(each["at"]),
                "symbol": each["symbol"],
                "action": each["action"],
                "answer": each["answer"],
                "reason": each["reason"],
                "by": each["model"],
                "would_have_made": None
                if each["would_have_made"] is None
                else money(each["would_have_made"]),
            }
            for each in said[:_NEWEST]
        ],
    }
