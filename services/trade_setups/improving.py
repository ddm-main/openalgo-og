"""Judges a setup with a change against the setup as it is, on the same past days. No I/O.

A change is chosen from the earlier days only. What it makes in the latest ones, which it was not
chosen from, is what says whether it is better.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from services.trade_setups import comparison
from services.trade_setups.comparison import Variant
from services.trade_setups.lessons import Suggestion
from services.trade_setups.results import Trade, date_of, day_of, split_totals


def earlier(trades: Sequence[Trade], days: Sequence[int]) -> list[Trade]:
    """The trades of the earlier days, which changes may be chosen from."""
    since = split_totals([], days, comparison.LATEST_SHARE)["latest_from"]
    return [trade for trade in trades if since is None or date_of(day_of(trade)) < since]


def _net(judged: Mapping[str, Any], part: str) -> float | None:
    figures = judged[part]
    return None if figures is None else float(figures["net"])


def _more(judged: Mapping[str, Any], own: Mapping[str, Any], part: str) -> bool:
    new, old = _net(judged, part), _net(own, part)
    return new is not None and old is not None and new > old


def judged(
    tried: Suggestion,
    config: Mapping[str, Any],
    trades: Sequence[Trade],
    days: Sequence[int],
    own: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """A tried setup's figures, every doubt about it, and whether it did better than ``own``.

    Better means more money in the earlier days and in the latest ones, after charges.
    """
    found = comparison.judge(
        Variant(tried.key, tried.title, dict(config), own=own is None), trades, days
    )
    if own is None:
        return {**found, "because": tried.because, "better": False}
    better = _more(found, own, "earlier") and _more(found, own, "latest")
    # A change that keeps nearly every trade out loses less without being any good.
    idle = found["all"]["trades"] == 0
    return {**found, "because": tried.because, "better": better and not idle}


def worth_joining(
    suggestions: Sequence[Suggestion], tried: Sequence[Mapping[str, Any]], own: Mapping[str, Any]
) -> list[Suggestion]:
    """The changes that did better in the earlier days, one of each kind of setting.

    The latest days are not looked at, or the joined test would have seen them already.
    """
    by_key = {row["rule"]: row for row in tried}
    good = [
        each
        for each in suggestions
        if each.key in by_key
        and by_key[each.key]["all"]["trades"] > 0
        and _more(by_key[each.key], own, "earlier")
    ]
    good.sort(key=lambda each: -(_net(by_key[each.key], "earlier") or 0.0))
    # Two extra confirmations together leave few trades, and two ways to protect a gain overlap.
    kept: dict[str, Suggestion] = {}
    for each in good:
        kept.setdefault(_FAMILY.get(each.key, each.key.split("_")[0]), each)
    return list(kept.values())


_FAMILY = {"to_entry": "protect", "sooner_trail": "protect"}

__all__ = ["earlier", "judged", "worth_joining"]
