"""One setup tried with every entry rule, and which of them are worth keeping. No I/O."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from services.trade_setups import results
from services.trade_setups.settings import FORMS, RULES, SetupError, parse_setup, rule_with

#: The last part of the period, kept apart: 20 days of 60.
LATEST_SHARE = 1 / 3
#: Fewer trades than this say little about a rule.
FEWEST_TRADES = 30
#: A rule must still make money without this many of its best trades.
BEST_LEFT_OUT = 2


class Doubt(StrEnum):
    """Why a rule should not be used, whatever it made."""

    FEW = "few"
    LOSES = "loses"
    LATEST_LOSES = "latest_loses"
    LUCKY = "lucky"


@dataclass(frozen=True, slots=True)
class Variant:
    """A setup with one entry rule in place of its own."""

    rule: str
    name: str
    #: The setup to test, or None when this rule does not fit the rest of it.
    setup: dict[str, Any] | None
    #: Whether this is the setup as the trader saved it.
    own: bool = False
    problem: str | None = None


def variants(setup: Mapping[str, Any], kind: str) -> list[Variant]:
    """The setup with each rule that can start a trade; its own rule keeps its own values."""
    tried = []
    for key, rule in RULES.items():
        if not rule.trigger or key in FORMS[kind].without_rules:
            continue
        own = setup["entry"]["trigger"]["rule"] == key
        if own:
            tried.append(Variant(key, rule.label, dict(setup), own=True))
            continue
        changed = {**setup, "entry": {**setup["entry"], "trigger": rule_with(key)}}
        try:
            tried.append(Variant(key, rule.label, parse_setup(changed, kind)))
        except SetupError as error:
            tried.append(Variant(key, rule.label, None, problem=str(error)))
    return tried


def _without_best(trades: Sequence[results.Trade]) -> float:
    """What the trades made without the few best ones."""
    nets = sorted((trade["net"] for trade in trades), reverse=True)
    return round(sum(nets[BEST_LEFT_OUT:]), 2)


def judge(variant: Variant, trades: Sequence[results.Trade], days: Sequence[int]) -> dict[str, Any]:
    """A tried rule's figures, and every reason not to use it."""
    figures = results.split_totals(trades, days, LATEST_SHARE)
    without_best = _without_best(trades)
    latest = figures["latest"]
    doubts = []
    if figures["all"]["trades"] < FEWEST_TRADES:
        doubts.append(Doubt.FEW)
    if figures["all"]["net"] <= 0:
        doubts.append(Doubt.LOSES)
    else:
        if latest is None or latest["net"] <= 0:
            doubts.append(Doubt.LATEST_LOSES)
        if without_best <= 0:
            doubts.append(Doubt.LUCKY)
    return {
        "rule": variant.rule,
        "name": variant.name,
        "own": variant.own,
        "config": variant.setup,
        "doubts": [doubt.value for doubt in doubts],
        "without_best": without_best,
        **figures,
    }


def ranked(tried: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rules worth keeping first, then by what each made. One that never traded comes last."""
    return sorted(
        tried,
        key=lambda row: (bool(row["doubts"]), row["all"]["trades"] == 0, -row["all"]["net"]),
    )
