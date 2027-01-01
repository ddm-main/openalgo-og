"""Whether a section is ready to trade today, and the morning reminder to log in to the broker."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from database import stock_filter_db
from database import trade_desk_db as store
from events.agent_events import NeedsYouEvent
from services.alerts.formatting import TRADE_DESK_ORIGIN
from services.stock_filter import scan
from services.stock_filter.clock import stored
from services.strategy_module.order_dispatch import resolve_session
from services.trade_desk import ai_check, market, settings, signals
from utils.broker_keys import token_still_current
from utils.event_bus import bus
from utils.trading_calendar import is_trading_day, next_trading_day

_NIFTY: market.Instrument = ("NIFTY", "NSE_INDEX")
#: The reminder comes from this minute of the day on, before the first stocks are looked for.
REMIND_FROM = 9 * 60
REMINDER = (
    "Log in to your broker. Your strategies are on, and without today's login no trade is opened "
    "and no stop loss is watched."
)


@dataclass(frozen=True, slots=True)
class Part:
    """One thing a day of trading needs. ``name`` is what the page links by."""

    name: str
    label: str
    ok: bool
    words: str


def logged_in_today(user_id: str) -> bool:
    """Whether the broker was logged in to since its sessions ended in the night."""
    try:
        api_key = scan.api_key_for(user_id)
    except scan.ScanError:
        return False
    _token, broker, _account, error = resolve_session(api_key)
    return not error and bool(broker) and token_still_current(user_id, str(broker))


def _prices(user_id: str) -> Part:
    found = market.prices([_NIFTY], scan.api_key_for(user_id)).get(_NIFTY)
    words = (
        "No price for NIFTY came. Log in to your broker again."
        if found is None
        else f"NIFTY is at {found.last:,.2f}."
    )
    return Part("prices", "Live prices", found is not None, words)


def _stocks(user_id: str, now: datetime) -> Part:
    _config, daily = scan.settings_for(user_id)
    if not daily:
        words = "Turn on Find stocks every trading day in Settings, under Stocks."
        return Part("stocks", "Stocks", False, words)
    listed = stock_filter_db.get_list(user_id, now.date())
    if listed is not None and listed["problem"]:
        return Part("stocks", "Stocks", False, listed["problem"])
    count = sum(not each["removed"] for each in listed["stocks"]) if listed else 0
    words = f"{count} on today's list." if count else "Today's list fills after the scan."
    return Part("stocks", "Stocks", True, words)


def _ai(needed: int) -> Part:
    ok = ai_check.can_ask(needed)
    words = "Asked before each new trade." if ok else "Add a model with its key, or no trade opens."
    return Part("ai", "AI check", ok, words)


def _strategies(user_id: str, kinds: Collection[str]) -> Part:
    on = [run for run in store.list_runs(user_id) if run["kind"] in kinds]
    words = f"{len(on)} running." if on else "None is running. Start one under Strategies."
    return Part("strategies", "Strategies", bool(on), words)


def look(user_id: str, kinds: Collection[str], now: datetime) -> tuple[str | None, list[Part]]:
    """Why there is no trading now, or None, and every part that trading needs."""
    today = now.date()
    if not is_trading_day(today):
        return f"The market is closed today. It opens on {next_trading_day(today):%A %d %B}.", []
    if now.hour * 60 + now.minute >= signals.MARKET_CLOSE:
        return f"The market has closed. It opens on {next_trading_day(today):%A %d %B}.", []
    logged_in = logged_in_today(user_id)
    words = "Logged in today." if logged_in else "Log in to your broker for today."
    parts = [Part("broker", "Broker", logged_in, words)]
    if logged_in:
        parts.append(_prices(user_id))
    if "option" not in kinds:
        parts.append(_stocks(user_id, now))
    config = settings.load(user_id)
    if config["ai_check"]:
        parts.append(_ai(settings.opinions_needed(config)))
    parts.append(_strategies(user_id, kinds))
    return None, parts


def remind(user_id: str, now: datetime) -> bool:
    """Ask once a day for the broker login, when a strategy needs it. True when it was asked."""
    midnight = stored(now).replace(hour=0, minute=0, second=0, microsecond=0)
    said = any(
        event["text"] == REMINDER and event["at"] >= midnight
        for event in store.list_events(user_id)
    )
    if said or logged_in_today(user_id):
        return False
    store.add_event(user_id, None, "problem", REMINDER, stored(now))
    bus.publish(
        NeedsYouEvent(
            username=user_id,
            kind="failed",
            origin=TRADE_DESK_ORIGIN,
            subject="Stock and option strategies",
            text=REMINDER,
        )
    )
    return True


__all__ = ["REMINDER", "REMIND_FROM", "Part", "logged_in_today", "look", "remind"]
