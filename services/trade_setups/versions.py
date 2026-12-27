"""What each version of a setup made: in its newest past test, in Sandbox and in Live."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from database import trade_desk_db
from database import trade_setups_db as store
from services.trade_setups import outcomes
from services.trade_setups.settings import complete


def _tested(
    tests: Sequence[tuple[dict[str, Any], dict[str, Any]]], config: dict[str, Any], kind: str
) -> dict[str, Any] | None:
    """The newest test of exactly these settings, in short. Its name then may be another one."""
    for row, short in tests:
        for figures, asked in zip(short["setups"], row["request"]["setups"], strict=True):
            if complete(asked["config"], kind) == config:
                return {
                    **figures,
                    "id": row["id"],
                    "from": short["from"],
                    "to": short["to"],
                    "days": short["days"],
                }
    return None


def _made(
    results: Sequence[tuple[str, datetime, float]],
    mode: str,
    first: datetime,
    last: datetime | None,
) -> dict[str, Any] | None:
    """What the trades asked for in a mode between two moments made, or None without any."""
    nets = [
        net
        for each, asked_at, net in results
        if each == mode and asked_at >= first and (last is None or asked_at < last)
    ]
    if not nets:
        return None
    return {
        "trades": len(nets),
        "wins": sum(net > 0 for net in nets),
        "net": round(sum(nets), 2),
    }


def history(user_id: str, setup: Mapping[str, Any]) -> list[dict[str, Any]]:
    """A setup's versions, the newest first, each with what it made.

    A running setup reads its settings again for every signal, so a trade
    belongs to the version that was saved last when it was asked for. Trades from
    before the oldest version kept are left out, because their settings are not known.

    Args:
        user_id: The trader.
        setup: The saved setup.
    """
    kind = setup["kind"]
    rows = store.list_versions(setup)
    tests = [
        pair for pair in outcomes.finished(user_id, kind) if not pair[0]["request"].get("replay")
    ]
    results = trade_desk_db.results_of(user_id, setup["id"])
    found = []
    until: datetime | None = None
    for row in rows:
        config, since = complete(row["config"], kind), row["saved_at"]
        found.append(
            {
                **row,
                "config": config,
                "test": _tested(tests, config, kind),
                "sandbox": _made(results, "sandbox", since, until),
                "live": _made(results, "live", since, until),
            }
        )
        until = since
    return found
