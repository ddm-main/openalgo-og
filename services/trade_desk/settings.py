"""What holds for every running setup together: one loss limit, Live on or off, the morning review."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from database import trade_desk_db as store
from services.trade_setups.settings import SetupError

START: dict[str, Any] = {
    "total_on": True,
    "total_loss": 1500,
    "review_on": True,
    "review_exit": False,
    "live_on": False,
}
_MOST = 100_000_000


def load(user_id: str) -> dict[str, Any]:
    saved = store.get_settings(user_id)
    return {name: saved.get(name, value) for name, value in START.items()}


def parse(raw: Any) -> dict[str, Any]:
    """Check the settings the page sent."""
    if not isinstance(raw, Mapping) or set(raw) != set(START):
        raise SetupError("The settings could not be read. Reload the page.")
    for name in ("total_on", "review_on", "review_exit", "live_on"):
        if not isinstance(raw[name], bool):
            raise SetupError("Each switch must be on or off. Reload the page.")
    loss = raw["total_loss"]
    if isinstance(loss, bool) or not isinstance(loss, (int, float)) or not 1 <= loss <= _MOST:
        raise SetupError("The loss limit for all setups must be 1 rupee or more.")
    return dict(raw)


def _limit(config: Mapping[str, Any]) -> float | None:
    return float(config["total_loss"]) if config["total_on"] else None


def save(user_id: str, config: Mapping[str, Any], today: date) -> None:
    """Save the settings. A looser loss limit starts the next day; a tighter one now."""
    known = [limit for limit in (total_limit(user_id, today), _limit(config)) if limit is not None]
    held = {"day": today.isoformat(), "limit": min(known, default=None)}
    store.save_settings(user_id, {**config, "held": held})


def total_limit(user_id: str, today: date) -> float | None:
    """The most every setup together may lose today, or None when there is no limit."""
    held = store.get_settings(user_id).get("held")
    if held is not None and held["day"] == today.isoformat():
        return None if held["limit"] is None else float(held["limit"])
    return _limit(load(user_id))
