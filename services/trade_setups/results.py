"""What a list of finished trades adds up to. No I/O."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, timedelta
from typing import Any

Trade = dict[str, Any]

#: The last part of the period, shown apart: a setup tuned on the first part has not seen it.
LATEST_SHARE = 0.3

_EPOCH = date(1970, 1, 1)


def date_of(day: int) -> str:
    return (_EPOCH + timedelta(days=day)).isoformat()


def day_of(trade: Mapping[str, Any]) -> int:
    """The day a trade opened, counted as candles count days."""
    return int((trade["entry_time"] + 19_800) // 86_400)


def hour_of(trade: Mapping[str, Any]) -> int:
    """The hour of the day in IST that a trade opened in: 9 for 09:15 to 09:59."""
    return int((trade["entry_time"] + 19_800) % 86_400 // 3_600)


def _largest_fall(nets: Iterable[float]) -> float:
    """The most the running total fell from its best point, as a positive amount."""
    total = best = fall = 0.0
    for net in nets:
        total += net
        best = max(best, total)
        fall = max(fall, best - total)
    return fall


def _longest_losing_row(nets: Iterable[float]) -> int:
    longest = row = 0
    for net in nets:
        row = row + 1 if net < 0 else 0
        longest = max(longest, row)
    return longest


def totals(trades: Sequence[Trade]) -> dict[str, Any]:
    """The figures of a set of trades, taken in the order they closed.

    An average or a rate over no trades is None, never zero.
    """
    ordered = sorted(trades, key=lambda trade: trade["exits"][-1]["time"])
    nets = [trade["net"] for trade in ordered]
    wins = [net for net in nets if net > 0]
    losses = [net for net in nets if net < 0]
    return {
        "trades": len(nets),
        "net": round(sum(nets), 2),
        "gross": round(sum(trade["gross"] for trade in ordered), 2),
        "charges": round(sum(trade["charges"] for trade in ordered), 2),
        "wins": len(wins),
        "win_rate": round(len(wins) / len(nets) * 100, 1) if nets else None,
        "average_win": round(sum(wins) / len(wins), 2) if wins else None,
        "average_loss": round(sum(losses) / len(losses), 2) if losses else None,
        "profit_factor": round(sum(wins) / -sum(losses), 2) if losses else None,
        "largest_fall": round(_largest_fall(nets), 2),
        "losing_row": _longest_losing_row(nets),
    }


def _grouped(trades: Sequence[Trade], by: Callable[[Trade], Any]) -> dict[Any, list[Trade]]:
    groups: dict[Any, list[Trade]] = defaultdict(list)
    for trade in trades:
        groups[by(trade)].append(trade)
    return groups


def _brief(name: str, value: Any, trades: Sequence[Trade]) -> dict[str, Any]:
    return {
        name: value,
        "trades": len(trades),
        "wins": sum(trade["net"] > 0 for trade in trades),
        "net": round(sum(trade["net"] for trade in trades), 2),
    }


def split_totals(
    trades: Sequence[Trade], days: Sequence[int], latest_share: float = LATEST_SHARE
) -> dict[str, Any]:
    """The figures of every trade, and of the earlier and the latest days apart."""
    latest = max(1, round(len(days) * latest_share)) if len(days) > 1 else 0
    split = days[-latest] if latest else None
    return {
        "all": totals(trades),
        "earlier": (None if split is None else totals([t for t in trades if day_of(t) < split])),
        "latest": None if split is None else totals([t for t in trades if day_of(t) >= split]),
        "latest_from": None if split is None else date_of(split),
    }


def summarise(
    trades: Sequence[Trade], days: Sequence[int], ended: dict[int, str], missed: dict[str, int]
) -> dict[str, Any]:
    """Everything the results page shows for one setup.

    Args:
        trades: The finished trades.
        days: Every day tested, oldest first, those without a trade included.
        ended: The days a limit ended, and which.
        missed: Signals not traded, by reason.
    """
    by_day = _grouped(trades, day_of)
    stocks = _grouped(trades, lambda trade: trade["symbol"])
    reasons = _grouped(trades, lambda trade: trade["exits"][-1]["reason"])
    sides = _grouped(trades, lambda trade: trade["side"])
    return {
        **split_totals(trades, days),
        "days": [
            {**_brief("date", date_of(day), by_day.get(day, [])), "ended": ended.get(day)}
            for day in days
        ],
        "stocks": sorted(
            (_brief("symbol", symbol, group) for symbol, group in stocks.items()),
            key=lambda row: -row["net"],
        ),
        "exits": sorted(
            (_brief("reason", reason, group) for reason, group in reasons.items()),
            key=lambda row: -row["trades"],
        ),
        "sides": [_brief("side", side, sides[side]) for side in ("buy", "sell") if side in sides],
        "missed": [
            {"reason": reason, "count": count}
            for reason, count in sorted(missed.items(), key=lambda item: -item[1])
        ],
        "trades": sorted(trades, key=lambda trade: (trade["entry_time"], trade["symbol"])),
    }


def _with_hours(summary: Mapping[str, Any]) -> dict[str, Any]:
    hours = _grouped(summary["trades"], hour_of)
    return {**summary, "hours": [_brief("hour", hour, hours[hour]) for hour in sorted(hours)]}


def by_hour(result: Mapping[str, Any]) -> dict[str, Any]:
    """A saved test's result, each strategy's trades also added up by the hour they opened in.

    Worked out from the trades when a test is read, so tests saved earlier show it too.
    """
    together = result.get("together")
    return {
        **result,
        "setups": [_with_hours(summary) for summary in result["setups"]],
        "together": None if together is None else _with_hours(together),
    }
