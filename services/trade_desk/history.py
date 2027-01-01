"""Trades as the pages show them: those of one day, what each day made, and each setup's record."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from datetime import date, datetime, timedelta
from typing import Any

from database import trade_desk_db as store
from services.stock_filter.clock import iso
from services.trade_desk.closing import risk_of
from services.trade_desk.context import direction, judged, open_gain
from services.trade_setups.keeping import is_kept


def money(value: float) -> float:
    return round(value, 2)


def exit_price(row: Mapping[str, Any]) -> float | None:
    """The average price a closed trade was let go at, or None while any of it is held."""
    if row["status"] != "closed" or row["entry_price"] is None or not row["quantity"]:
        return None
    return money(row["entry_price"] + direction(row) * row["gross"] / row["quantity"])


def trade_reply(row: Mapping[str, Any], setup_id: int, setup: str) -> dict[str, Any]:
    """One trade with the id and the name of the setup that took it."""
    risk = row["state"].get("risk", {})
    follows, risked = judged(row), risk_of(row)
    return {
        "id": row["id"],
        "run_id": row["run_id"],
        "setup_id": setup_id,
        "setup": setup,
        "mode": row["mode"],
        "symbol": row["symbol"],
        "exchange": row["exchange"],
        "action": row["action"],
        "side": row["side"],
        "signal_symbol": row["signal_symbol"],
        "judged_on": follows[0],
        "status": row["status"],
        "quantity": row["quantity"],
        "held": row["held"],
        "entry_price": row["entry_price"],
        "last_price": row["last_price"],
        "exit_price": exit_price(row),
        "amount": None
        if row["entry_price"] is None
        else money(row["entry_price"] * row["quantity"]),
        "risked": None if risked is None else money(risked),
        "why": row["state"].get("why", ""),
        "score": row["state"].get("score"),
        "ai": row["state"].get("ai", ""),
        "added": (row["state"].get("buys") or {}).get("added", 0),
        "kept": is_kept(row["config"]),
        "stop": risk.get("stop_price"),
        "target": risk.get("target_price"),
        "money": money(row["gross"] - row["charges"] + open_gain(row)),
        "charges": money(row["charges"]),
        "exit_reason": row["exit_reason"],
        "note": row["note"],
        "closing": bool(row["state"].get("closing")) or row["close_asked"],
        "opened_at": iso(row["opened_at"]),
        "closed_at": iso(row["closed_at"]),
    }


def _midnight(day: date) -> datetime:
    return datetime.combine(day, datetime.min.time())


def trades_on(user_id: str, kinds: Collection[str], day: date) -> list[dict[str, Any]]:
    """Every trade of these kinds that opened or closed on a day, the first opened first."""
    runs = store.runs_of(user_id)
    first = _midnight(day)
    return [
        trade_reply(row, *runs[row["run_id"]][1:])
        for row in store.trades_between(user_id, first, first + timedelta(days=1))
        if row["run_id"] in runs and runs[row["run_id"]][0] in kinds
    ]


def days_between(
    user_id: str, kinds: Collection[str], first: date, last: date
) -> list[dict[str, Any]]:
    """What each day's closed trades made, Sandbox and Live apart, oldest first."""
    runs = store.runs_of(user_id)
    days: dict[tuple[date, str], dict[str, Any]] = {}
    for row in store.closed_between(user_id, _midnight(first), _midnight(last) + timedelta(days=1)):
        if row["run_id"] not in runs or runs[row["run_id"]][0] not in kinds:
            continue
        day, net = row["closed_at"].date(), row["gross"] - row["charges"]
        found = days.setdefault(
            (day, row["mode"]),
            {"date": day.isoformat(), "mode": row["mode"], "trades": 0, "wins": 0, "net": 0.0},
        )
        found["trades"] += 1
        found["wins"] += net > 0
        found["net"] += net
    return [{**found, "net": money(found["net"])} for _key, found in sorted(days.items())]
