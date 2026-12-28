"""Why a strategy's own trades went as they did, and why its signals were not traded."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any

from database import stock_filter_db, trade_setups_db
from database import trade_desk_db as store
from services.stock_filter import scan
from services.trade_desk import history, signals, watching
from services.trade_setups import lessons, past_candles
from services.trade_setups.rules import Candles
from services.trade_setups.settings import SetupError, complete, parse_setup

#: The newest trades looked at when every day is asked for.
MOST_TRADES = 200
_MINUTES = 5


def _seconds(moment: str) -> int:
    return int(datetime.fromisoformat(moment).timestamp())


def _as_tested(trade: Mapping[str, Any]) -> dict[str, Any]:
    """A closed trade in the shape a past test's trades have."""
    return {
        "symbol": trade["symbol"],
        "index": trade["signal_symbol"],
        "side": "buy" if trade["action"] == "BUY" else "sell",
        "entry_time": _seconds(trade["opened_at"]),
        "entry_price": trade["entry_price"],
        "why": trade["why"],
        "quantity": trade["quantity"],
        "stop": trade["stop"],
        "target": trade["target"],
        "judged_on": trade["judged_on"],
        "exits": [
            {
                "time": _seconds(trade["closed_at"]),
                "price": trade["exit_price"],
                "quantity": trade["quantity"],
                "reason": trade["exit_reason"] or "elsewhere",
            }
        ],
        "gross": round(trade["money"] + trade["charges"], 2),
        "charges": trade["charges"],
        "net": trade["money"],
    }


def _candles(trade: Mapping[str, Any], now: datetime, api_key: str) -> Candles | None:
    """The traded symbol's candles from the day it was opened to the end of the day it closed."""
    first = datetime.fromisoformat(trade["opened_at"]).date()
    last = datetime.fromisoformat(trade["closed_at"]).date()
    symbol, exchange = trade["symbol"], trade["exchange"]
    if last == now.date():
        whole = watching.today_candles((symbol, exchange), _MINUTES, now, api_key)
    else:
        whole = past_candles.load((exchange, symbol, _MINUTES), first, last, api_key)
    return None if whole is None else past_candles.between(whole, first, last)


def _untraded(
    user_id: str, setup: Mapping[str, Any], day: date, now: datetime
) -> list[dict[str, Any]]:
    """The day's signals that did not become trades, each with why, over the stocks watched."""
    config = parse_setup(complete(setup["config"], setup["kind"]), setup["kind"])
    as_run = {"kind": setup["kind"], "user_id": user_id}
    watched = signals.watched(as_run, config, day)
    found = []
    for symbol, _exchange in watched:
        try:
            seen = watching.view(user_id, setup["id"], symbol, day, now)
        except SetupError:
            # A stock without prices has no signal to tell of; its own chart says so.
            continue
        found += [
            {"symbol": symbol, **{key: each[key] for key in ("at", "side", "price", "why", "said")}}
            for each in seen["signals"]
            if not each["traded"]
        ]
    return sorted(found, key=lambda each: each["at"])


def _watches(user_id: str, setup: Mapping[str, Any], day: date) -> bool:
    """Whether the day's signals can be told: it has a list, or stocks of its own."""
    if setup["kind"] == "swing":
        return False
    if setup["kind"] == "option" or setup["config"]["entry"].get("stocks") == "chosen":
        return True
    return stock_filter_db.get_list(user_id, day, "stock") is not None


def study(
    user_id: str, setup_id: int, mode: str, day: date | None, now: datetime
) -> dict[str, Any]:
    """A strategy's closed trades in a mode with what each shows, on a day or on every day.

    Raises:
        SetupError: When the strategy is gone; the message is for the trader.
        ScanError: When there is no API key yet.
        CandlesUnavailable: When the broker is not logged in.
    """
    saved = trade_setups_db.get_setup(user_id, setup_id)
    if saved is None:
        raise SetupError("That strategy is no longer saved. Reload the page.")
    midnight = datetime.min.time()
    first = datetime(2000, 1, 1) if day is None else datetime.combine(day, midnight)  # noqa: DTZ001 - stored times are IST without a zone
    last = datetime.combine(day or now.date(), midnight) + timedelta(days=1)
    runs = {run_id: run for run_id, run in store.runs_of(user_id).items() if run[1] == setup_id}
    rows = [
        row
        for row in store.closed_between(user_id, first, last)
        if row["run_id"] in runs and row["mode"] == mode and row["entry_price"] is not None
    ][-MOST_TRADES:]
    api_key = scan.api_key_for(user_id)
    studied = []
    for row in rows:
        trade = history.trade_reply(row, *runs[row["run_id"]][1:])
        if trade["opened_at"] is None or trade["exit_price"] is None:
            continue
        # Judged by the stop loss it began with, before that was trailed.
        plain = {**_as_tested(trade), "stop": row["first_stop"]}
        studied.append(lessons.study(plain, _candles(trade, now, api_key)))
    config = parse_setup(complete(saved["config"], saved["kind"]), saved["kind"])
    tells = day is not None and _watches(user_id, saved, day)
    return {
        "trades": studied,
        "lessons": lessons.groups(studied),
        "suggestions": _titles(config, saved["kind"], studied),
        "untraded": _untraded(user_id, saved, day, now) if day is not None and tells else None,
    }


def _titles(
    config: dict[str, Any], kind: str, studied: Sequence[Mapping[str, Any]]
) -> list[dict[str, str]]:
    return [
        {"title": each.title, "because": each.because}
        for each in lessons.suggest(config, kind, studied)
    ]


__all__ = ["study"]
