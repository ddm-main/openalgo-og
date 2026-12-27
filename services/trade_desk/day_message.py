"""One message after the market closes: the day's trades, what they made, and why each ended."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from database import trade_desk_db as store
from events.desk_events import SetupDayEvent
from services.agent.data_text import indian_grouped
from services.stock_filter.clock import stored
from services.trade_desk import settings
from services.trade_desk.closing import words_for
from utils.event_bus import bus

Row = Mapping[str, Any]

#: Trades named one by one. A channel cuts a longer message off.
MOST_TRADES = 15
_NAMES = {"sandbox": "Sandbox", "live": "Live"}


def _bounds(now: datetime) -> tuple[datetime, datetime]:
    first = stored(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return first, first + timedelta(days=1)


def _net(row: Row) -> float:
    return float(row["gross"] - row["charges"])


def _made(net: float) -> str:
    amount = indian_grouped(round(abs(net), 2))
    return f"made {amount} rupees" if net >= 0 else f"lost {amount} rupees"


def _count(number: int, thing: str) -> str:
    return f"{number} {thing}" if number == 1 else f"{number} {thing}s"


def _total(mode: str, rows: Sequence[Row]) -> str:
    won = sum(_net(row) > 0 for row in rows)
    charges = indian_grouped(round(sum(row["charges"] for row in rows), 2))
    return (
        f"{_NAMES[mode]}: {_count(len(rows), 'trade')} closed, {won} won, "
        f"{_made(sum(map(_net, rows)))} after charges of {charges} rupees."
    )


def _trade(row: Row, name: str) -> str:
    why = words_for(row["exit_reason"])
    return f"{row['symbol']} {_made(_net(row))} because {why} ({name})."


def _still_open(mode: str, rows: Sequence[Row]) -> str:
    return f"{_NAMES[mode]}, still open: {', '.join(row['symbol'] for row in rows)}."


def _not_traded(runs: Sequence[Row], traded: set[int]) -> list[str]:
    """The setups that are on and took no trade, with what the page says about them."""
    quiet = [run for run in runs if run["id"] not in traded]
    return [
        f"{run['name']} ({_NAMES[run['mode']]}) took no trade today. {run['note']}".rstrip()
        for run in quiet
    ]


def words(user_id: str, now: datetime) -> tuple[str, ...]:
    """The day in lines, or none when no setup was on and nothing traded."""
    rows = store.trades_between(user_id, *_bounds(now))
    names = store.runs_of(user_id)
    lines: list[str] = []
    named = 0
    for mode in ("live", "sandbox"):
        closed = [row for row in rows if row["mode"] == mode and row["status"] == "closed"]
        if closed:
            lines.append(_total(mode, closed))
            shown = closed[: max(MOST_TRADES - named, 0)]
            lines += [_trade(row, names[row["run_id"]][2]) for row in shown]
            named += len(shown)
            if len(closed) > len(shown):
                lines.append(f"And {len(closed) - len(shown)} more on the Run page.")
        still = [
            row
            for row in store.active_trades(user_id)
            if row["mode"] == mode and row["opened_at"] is not None
        ]
        if still:
            lines.append(_still_open(mode, still))
    traded = {row["run_id"] for row in rows}
    return (*lines, *_not_traded(store.list_runs(user_id), traded))


def waiting(now: datetime) -> list[str]:
    """The traders whose day is over and not sent yet."""
    return [
        user_id
        for user_id in store.users_between(*_bounds(now))
        if not store.day_claimed(user_id, now.date()) and settings.load(user_id)["day_message"]
    ]


def send(user_id: str, now: datetime) -> bool:
    """Send a trader's day to their alert channels, once.

    Returns:
        Whether it was sent now.
    """
    lines = words(user_id, now)
    # Taken before it is sent: a message lost in a crash is better than one sent twice.
    if not lines or not store.claim_day(user_id, now.date()):
        return False
    bus.publish(SetupDayEvent(username=user_id, lines=lines))
    return True
