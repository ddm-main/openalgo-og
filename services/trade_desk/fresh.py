"""Start fresh: saves what Sandbox has made as a round, then clears its trades and money.

Strategies stay switched on with their settings, and nothing of Live is touched. An open Sandbox
trade ends in the round at its last price; no order is sent, because the account it is in is cleared.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any

from database import strategy_module_db
from database import trade_desk_db as store
from services import sandbox_reset
from services.analyzer_service import mode_transition
from services.stock_filter.clock import iso, stored
from services.trade_desk import desk, settings
from services.trade_desk.context import Row, open_gain
from services.trade_desk.history import money
from services.trade_setups.settings import SetupError
from utils.keyed_locks import LockBusy
from utils.runtime import gthread_active

_BUSY = "OpenAlgo is placing a trade right now. Try again in a minute."
#: Seconds to wait for the desk's pass, which may be asking the broker for prices.
_WAIT = 20
_ELSEWHERE = "Stop the Sandbox strategies on the Strategy page first. Their trades would be lost."


def _net(row: Row) -> float:
    return float(row["gross"] - row["charges"] + open_gain(row))


def _kept(row: Row, name: str) -> dict[str, Any]:
    """A trade as a round remembers it."""
    return {
        "strategy": name,
        "symbol": row["symbol"],
        "action": row["action"],
        "quantity": row["quantity"],
        "entry_price": row["entry_price"],
        "last_price": row["last_price"],
        "net": money(_net(row)),
        "charges": money(row["charges"]),
        "opened_at": iso(row["opened_at"]),
        "closed_at": iso(row["closed_at"]),
        "ended": "fresh_start" if row["status"] != "closed" else row["exit_reason"],
        "why": row["state"].get("why", ""),
        "score": row["state"].get("score"),
        "ai": row["state"].get("ai", ""),
    }


def _summary(rows: Iterable[Row]) -> dict[str, Any]:
    nets = [(_net(row), float(row["charges"])) for row in rows]
    return {
        "trades": len(nets),
        "wins": sum(net > 0 for net, _paid in nets),
        "net": money(sum(net for net, _paid in nets)),
        "charges": money(sum(paid for _net_, paid in nets)),
    }


def _result(user_id: str, rows: list[Row]) -> dict[str, Any]:
    runs = store.runs_of(user_id)
    of_setup: dict[int, list[Row]] = {}
    names: dict[int, tuple[str, str]] = {}
    for row in rows:
        kind, setup_id, name = runs[row["run_id"]]
        of_setup.setdefault(setup_id, []).append(row)
        names[setup_id] = (kind, name)
    return {
        **_summary(rows),
        "strategies": [
            {
                "setup_id": setup_id,
                "kind": names[setup_id][0],
                "name": names[setup_id][1],
                **_summary(found),
            }
            for setup_id, found in of_setup.items()
        ],
        "kept": [_kept(row, runs[row["run_id"]][2]) for row in rows],
    }


def shown(user_id: str) -> dict[str, Any]:
    """What a fresh start would clear, and the rounds before it."""
    rows = store.sandbox_trades(user_id)
    config = settings.load(user_id)
    rounds = store.rounds_of(user_id)
    return {
        **_summary(rows),
        "open": sum(row["status"] != "closed" for row in rows),
        "stock_money": config["stock_money"],
        "option_money": config["option_money"],
        "rounds": [
            {
                "number": len(rounds) - place,
                "started_at": iso(each["started_at"]),
                "ended_at": iso(each["ended_at"]),
                **{name: value for name, value in each["result"].items() if name != "kept"},
            }
            for place, each in enumerate(rounds)
        ],
    }


def _clear(user_id: str, config: Mapping[str, Any], now: datetime) -> None:
    rows = store.sandbox_trades(user_id)
    capital = Decimal(str(config["stock_money"])) + Decimal(str(config["option_money"]))
    # The engine threads fill orders beside this request under gthread only.
    paused = sandbox_reset.pause_engines() if gthread_active() else None
    try:
        store.start_round(
            user_id,
            _result(user_id, rows) if rows else None,
            {name: config[name] for name in ("stock_money", "option_money")},
            stored(now),
            lambda: sandbox_reset.wipe_account(user_id, capital, keep=True),
        )
    finally:
        if paused is not None:
            sandbox_reset.resume_engines(paused)
    desk.forget({row["id"] for row in rows})


def start(user_id: str, asked: Mapping[str, Any], now: datetime) -> None:
    """Clear the Sandbox and begin again with the money asked for.

    Raises:
        SetupError: When the money is wrong or something would be lost; the message is for the
            trader.
    """
    config = settings.parse({**settings.load(user_id), **asked})
    if strategy_module_db.count_open_sandbox_runs(user_id):
        raise SetupError(_ELSEWHERE)
    # A pass that began before would write its trades back after they were cleared.
    if not desk.passing.acquire(timeout=_WAIT):
        raise SetupError(_BUSY)
    try:
        with mode_transition():
            _clear(user_id, config, now)
    except LockBusy as error:
        raise SetupError(_BUSY) from error
    finally:
        desk.passing.release()
