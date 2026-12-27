"""What must be right before a setup starts, in Sandbox or Live."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from database import trade_desk_db as store
from services.stock_filter import scan
from services.strategy_module.order_dispatch import resolve_session
from services.trade_desk import market, settings, signals
from services.trade_desk.contracts import INDEXES, expiries
from services.trade_setups import keeping
from services.trade_setups.settings import minutes_of
from utils.logging import get_logger
from utils.trading_calendar import is_trading_day, next_trading_day

logger = get_logger(__name__)

#: Brokers and the Sandbox close intraday positions themselves from about now.
_BROKER_CLOSES = 15 * 60 + 15


@dataclass(frozen=True, slots=True)
class Check:
    label: str
    ok: bool
    words: str
    #: Whether the setup may not start without it.
    needed: bool = True


@dataclass(frozen=True, slots=True)
class Asked:
    """The setup and mode being checked."""

    user_id: str
    kind: str
    setup_id: int
    setup: Mapping[str, Any]
    mode: str
    now: datetime
    api_key: str


def _broker(asked: Asked) -> Check:
    _token, broker, _account, error = resolve_session(asked.api_key)
    ok = not error and bool(broker)
    words = "Logged in." if ok else "Log in to your broker. Prices and orders need it."
    return Check("Broker", ok, words)


def _prices(asked: Asked) -> Check:
    nifty = market.prices([("NIFTY", "NSE_INDEX")], asked.api_key).get(("NIFTY", "NSE_INDEX"))
    if nifty is None:
        return Check("Live prices", False, "No price for NIFTY came. Log in to your broker again.")
    return Check("Live prices", True, f"NIFTY is at {nifty.last:.2f}.")


def _day(asked: Asked) -> Check:
    today = asked.now.date()
    if not is_trading_day(today):
        words = f"The market is closed today. The next trading day is {next_trading_day(today):%A %d %B}."
        return Check("Trading day", False, words, needed=False)
    ok = asked.now.hour * 60 + asked.now.minute < signals.MARKET_CLOSE
    words = "The market is open today."
    if not ok:
        words = (
            f"The market has closed. The next trading day is {next_trading_day(today):%A %d %B}."
        )
    return Check("Trading day", ok, words, needed=False)


def _stocks(asked: Asked) -> Check:
    if asked.kind == "option":
        index = asked.setup["option"]["index"]
        days = expiries(index, asked.now.date())
        if not days:
            return Check(
                "Options", False, "Your broker's option list is not here. Open Master Contract."
            )
        return Check(
            "Options", True, f"{index} on {INDEXES[index][0]}, next expiry {days[0]:%d %b}."
        )
    watched = signals.watched(
        {"user_id": asked.user_id, "kind": asked.kind}, asked.setup, asked.now.date()
    )
    if asked.setup["entry"]["stocks"] == "chosen":
        listed = scan.listed_symbols("NSE", "symbol")
        unknown = [symbol for symbol, _exchange in watched if symbol not in listed]
        if unknown:
            return Check("Stocks", False, f"NSE has no stock called {unknown[0]}.")
        return Check("Stocks", True, f"{len(watched)} chosen.")
    swing = asked.kind == "swing"
    _config, daily = scan.settings_for(asked.user_id, "swing" if swing else "stock")
    if not daily:
        page = "Swing Stocks" if swing else "Intraday Stocks"
        return Check(
            "Stocks", False, f"Turn on Run every trading day in Configure on the {page} page."
        )
    if not watched:
        when = "It is made at 8 AM on trading days." if swing else "It fills after the scan."
        return Check("Stocks", True, f"Today's list is empty so far. {when}")
    return Check("Stocks", True, f"{len(watched)} on today's list.")


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _money(asked: Asked) -> Check:
    from services.funds_service import get_funds_with_auth
    from services.sandbox_service import sandbox_get_funds

    if asked.mode == "sandbox":
        ok, reply, _code = sandbox_get_funds(asked.api_key, {"apikey": asked.api_key})
    else:
        token, broker, _account, error = resolve_session(asked.api_key)
        if error or token is None or broker is None:
            return Check("Money", False, "Your balance could not be read. Log in to your broker.")
        ok, reply, _code = get_funds_with_auth(token, broker)
    free = _number((reply.get("data") or {}).get("availablecash")) if ok else None
    if free is None:
        return Check("Money", False, "Your balance could not be read. Try again.")
    capital = asked.setup["quantity"]["capital"]
    where = asked.mode.capitalize()
    if free < capital:
        return Check(
            "Money",
            False,
            f"{where} has {free:,.0f} rupees free, less than this strategy's {capital:,.0f}.",
        )
    return Check("Money", True, f"{where} has {free:,.0f} rupees free.")


def _both_sections(asked: Asked) -> Check:
    """Whether the Sandbox can hold what stocks and options are each allowed."""
    from services.sandbox_service import sandbox_get_funds

    config = settings.load(asked.user_id)
    allowed = config["stock_money"] + config["option_money"]
    ok, reply, _code = sandbox_get_funds(asked.api_key, {"apikey": asked.api_key})
    data = (reply.get("data") or {}) if ok else {}
    free, used = _number(data.get("availablecash")), _number(data.get("utiliseddebits"))
    label = "Money for both sections"
    if free is None or used is None:
        return Check(label, False, "The Sandbox balance could not be read.", needed=False)
    if free + used < allowed:
        words = (
            f"Stocks and options may use {allowed:,.0f} rupees together, and the Sandbox has "
            f"{free + used:,.0f}. Raise its starting capital on the Sandbox page, or they will "
            "take money from each other."
        )
        return Check(label, False, words, needed=False)
    return Check(label, True, "Stocks and options each have their own.", needed=False)


def _close_time(asked: Asked) -> Check:
    at = asked.setup["times"].get("square_off")
    if at is None:
        return Check("Closing time", True, "Trades are kept for days.")
    ok = minutes_of(at) < _BROKER_CLOSES
    words = (
        f"Every trade {'not kept for swing ' if keeping.settings_of(asked.setup) else ''}is closed "
        f"at {at}."
        if ok
        else (
            f"Closing at {at} is too late, because brokers close intraday trades from 15:15. "
            "Choose an earlier time."
        )
    )
    return Check("Closing time", ok, words)


def _unclear(asked: Asked) -> Check:
    rows = [row for row in store.active_trades(asked.user_id) if row["status"] == "check"]
    if rows:
        return Check(
            "Earlier trades", False, f"Answer the question about {rows[0]['symbol']} first."
        )
    return Check("Earlier trades", True, "None needs you.")


def _alerts(_asked: Asked) -> Check:
    from services.alerts.categories import NEEDS_YOU, SETUP_TRADES
    from services.alerts.registry import CHANNELS
    from services.alerts.router import receivers

    problems, trades = (bool(receivers(group, CHANNELS)) for group in (NEEDS_YOU, SETUP_TRADES))
    if problems and trades:
        words = "Trades and problems are sent to you."
    elif problems:
        words = "Problems are sent to you. Tick Stock and option strategies on the Alerts page to get trades too."
    elif trades:
        words = "Trades are sent to you. Tick Needs you on the Alerts page to get problems too."
    else:
        words = "Nothing is sent to your phone. Turn on WhatsApp or another channel under Alerts."
    return Check("Alerts", problems and trades, words, needed=False)


def _live_on(asked: Asked) -> Check:
    on = settings.live_allowed(settings.load(asked.user_id), asked.kind)
    name = "options" if settings.section_name(asked.kind) == "option" else "stocks"
    words = f"You turned it on for {name}."
    if not on:
        words = f"Live is off for {name} in the settings below."
    return Check("Live allowed", on, words)


def _tried(asked: Asked) -> Check:
    needed = settings.load(asked.user_id)["live_days"]
    days = store.days_traded(asked.user_id, asked.setup_id, "sandbox")
    return Check(
        "Sandbox days", days >= needed, f"It traded on {days} of the {needed} days needed."
    )


def _earned(asked: Asked) -> Check:
    """Whether the setup made money in Sandbox after charges, over every day it traded there."""
    made = store.net_between(
        asked.user_id, asked.setup_id, "sandbox", datetime.min, asked.now.replace(tzinfo=None)
    )
    words = f"It {'made' if made >= 0 else 'lost'} {abs(made):,.0f} rupees after charges."
    return Check(
        "Sandbox profit", made > 0, words, needed=settings.load(asked.user_id)["live_profit"]
    )


def _stop_order(asked: Asked) -> Check:
    on_price = asked.setup.get("option", {}).get("judge_by") != "index"
    ok = asked.setup["exits"]["exchange_stop"]["on"] and on_price
    words = (
        "Every trade gets one."
        if ok
        else ("Turn on Stop order at the exchange, with the stop loss on the option price.")
    )
    return Check("Stop order at the exchange", ok, words)


def _fixed_address(_asked: Asked) -> Check:
    return Check(
        "Fixed internet address",
        True,
        "Your broker takes orders only from the address you registered. OpenAlgo cannot check it.",
        needed=False,
    )


_BOTH: tuple[Callable[[Asked], Check], ...] = (
    _broker,
    _prices,
    _day,
    _stocks,
    _money,
    _close_time,
    _unclear,
    _alerts,
)
_LIVE: tuple[Callable[[Asked], Check], ...] = (
    _live_on,
    _tried,
    _earned,
    _stop_order,
    _fixed_address,
)


def run_checks(asked: Asked) -> list[Check]:
    """Every check, each with what to do when it fails."""
    done = []
    for check in (*_BOTH, *(_LIVE if asked.mode == "live" else (_both_sections,))):
        try:
            done.append(check(asked))
        except Exception:
            logger.exception("Ready check %s failed", check.__name__)
            done.append(
                Check(
                    check.__name__.strip("_").replace("_", " ").capitalize(),
                    False,
                    "This could not be checked. Try again.",
                )
            )
    return done


def asked_now(user_id: str, setup: Mapping[str, Any], mode: str, now: datetime) -> Asked:
    """The question for a saved setup, with its settings already checked."""
    return Asked(
        user_id, setup["kind"], setup["id"], setup["config"], mode, now, scan.api_key_for(user_id)
    )


__all__ = ["Asked", "Check", "asked_now", "run_checks"]
