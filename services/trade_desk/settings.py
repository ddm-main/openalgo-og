"""What holds for running setups together: each section's money and trades, one loss limit, Live."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from database import trade_desk_db as store
from services.trade_setups.settings import SetupError

START: dict[str, Any] = {
    "total_on": True,
    "total_loss": 1500,
    "total_close": False,
    "review_on": True,
    "review_exit": False,
    "live_stock": False,
    "live_option": False,
    "live_days": 10,
    "live_profit": True,
    "stock_money": 100_000,
    "stock_open": 5,
    "option_money": 100_000,
    "option_open": 5,
    "save_options": True,
    "live_candles": True,
    "day_message": True,
    "skip_held": False,
    "ai_check": False,
    "ai_two": False,
}
_MOST = 100_000_000
_LEAST_MONEY = 1_000
_MOST_OPEN = 50
_MOST_LIVE_DAYS = 250


@dataclass(frozen=True, slots=True)
class Section:
    """Stocks or options: what its setups may use together, in Sandbox and in Live each."""

    name: str
    money: float
    most_open: int


def section_name(kind: str) -> str:
    """The section a kind of setup belongs to. Swing trades are stock trades."""
    return "option" if kind == "option" else "stock"


def section(config: Mapping[str, Any], kind: str) -> Section:
    name = section_name(kind)
    return Section(name, float(config[f"{name}_money"]), int(config[f"{name}_open"]))


def opinions_needed(config: Mapping[str, Any]) -> int:
    """How many AIs must answer before a trade is placed."""
    return 2 if config["ai_two"] else 1


def live_allowed(config: Mapping[str, Any], kind: str) -> bool:
    """Whether setups of a kind may start with real money."""
    return config[f"live_{section_name(kind)}"] is True


def load(user_id: str) -> dict[str, Any]:
    saved = store.get_settings(user_id)
    if "live_on" in saved:
        # One switch for both, before each had its own.
        saved = {"live_stock": saved["live_on"], "live_option": saved["live_on"], **saved}
    return {name: saved.get(name, value) for name, value in START.items()}


def parse(raw: Any) -> dict[str, Any]:
    """Check the settings the page sent."""
    if not isinstance(raw, Mapping) or set(raw) != set(START):
        raise SetupError("The settings could not be read. Reload the page.")
    for name in (name for name, value in START.items() if isinstance(value, bool)):
        if not isinstance(raw[name], bool):
            raise SetupError("Each switch must be on or off. Reload the page.")
    loss = raw["total_loss"]
    if isinstance(loss, bool) or not isinstance(loss, (int, float)) or not 1 <= loss <= _MOST:
        raise SetupError("The loss limit for all strategies must be 1 rupee or more.")
    days = raw["live_days"]
    if type(days) is not int or not 1 <= days <= _MOST_LIVE_DAYS:
        raise SetupError(f"The Sandbox days before Live must be from 1 to {_MOST_LIVE_DAYS}.")
    for name, words in (("stock", "stocks"), ("option", "options")):
        money, most = raw[f"{name}_money"], raw[f"{name}_open"]
        if (
            isinstance(money, bool)
            or not isinstance(money, (int, float))
            or not _LEAST_MONEY <= money <= _MOST
        ):
            raise SetupError(f"The money for {words} must be 1,000 rupees or more.")
        if type(most) is not int or not 1 <= most <= _MOST_OPEN:
            raise SetupError(f"The most open trades for {words} must be from 1 to {_MOST_OPEN}.")
    return dict(raw)


def day_loss(config: Mapping[str, Any]) -> float | None:
    """The most every setup together may lose in a day, or None when that limit is off."""
    return float(config["total_loss"]) if config["total_on"] else None


def save(user_id: str, config: Mapping[str, Any], today: date) -> None:
    """Save the settings. A looser loss limit starts the next day; a tighter one now."""
    known = [
        limit for limit in (total_limit(user_id, today), day_loss(config)) if limit is not None
    ]
    held = {"day": today.isoformat(), "limit": min(known, default=None)}
    store.save_settings(user_id, {**config, "held": held})


def total_limit(user_id: str, today: date) -> float | None:
    """The most every setup together may lose today, or None when there is no limit."""
    held = store.get_settings(user_id).get("held")
    if held is not None and held["day"] == today.isoformat():
        return None if held["limit"] is None else float(held["limit"])
    return day_loss(load(user_id))
