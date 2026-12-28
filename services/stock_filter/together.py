"""The intraday and the swing list of a day as one list. No I/O: every input is an argument.

They are kept apart in the database, because a strategy trades one or the other.
The page shows one row for each stock, which says what it is for.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

#: What a stock is listed for: trades closed the same day, trades kept for days, or both.
Hold = Literal["day", "swing", "both"]
Row = Mapping[str, Any]


def rows(day: Sequence[Row], swing: Sequence[Row]) -> list[dict[str, Any]]:
    """One row for each stock: the intraday ones first, then those only on the swing list.

    A stock on both keeps the values its scan found, with the trend of the swing
    list. One taken off a list no longer counts for it, and is shown as removed
    only when no list has it any more.
    """
    trends = {row["symbol"]: row for row in swing}
    found = []
    for row in day:
        other = trends.pop(row["symbol"], None)
        if other is not None and row["removed"] and not other["removed"]:
            # Only the swing list still has it, so its side and values are the ones that count.
            found.append({**other, "hold": "swing"})
            continue
        both = other is not None and not other["removed"] and other["side"] == row["side"]
        found.append(
            {
                **row,
                "hold": "both" if both and not row["removed"] else "day",
                "trend_pct": None if other is None else other["trend_pct"],
            }
        )
    return found + [{**row, "hold": "swing"} for row in trends.values()]


def lists(day: Mapping[str, Any] | None, swing: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """A day's two lists as one, or None when neither was tried.

    ``scanned_at`` and ``checked_at`` are the intraday scan's. ``swing_at`` is when the swing
    list was made.
    """
    have = [found for found in (day, swing) if found is not None]
    if not have:
        return None
    return {
        "trade_date": have[0]["trade_date"],
        "scanned_at": None if day is None else day["scanned_at"],
        "checked_at": None if day is None else day["checked_at"],
        "swing_at": None if swing is None else swing["scanned_at"],
        "problems": list(dict.fromkeys(each["problem"] for each in have if each["problem"])),
        "checked": 0 if day is None else day["checked"],
        "not_checked": 0 if day is None else day["not_checked"],
        "stocks": rows(
            [] if day is None else day["stocks"], [] if swing is None else swing["stocks"]
        ),
    }


__all__ = ["Hold", "lists", "rows"]
