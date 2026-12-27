"""One setup tried with every entry rule: which rules are tried, and which are kept."""

import copy

import pytest

from services.trade_setups import comparison
from services.trade_setups.settings import starting_setup

RULES = [
    "opening_range",
    "average_cross",
    "price_average",
    "supertrend",
    "vwap",
    "rsi",
    "macd",
    "bollinger",
    "stochastic",
    "sar",
    "donchian",
    "cci",
    "previous_day",
    "pivot_range",
]
DAYS = list(range(20_000, 20_060))


def trades(nets, first=0):
    """A trade a day from the ``first`` day, each closing a minute after it opened."""
    made = []
    for at, net in enumerate(nets):
        opened = (DAYS[first + at % (60 - first)]) * 86_400 + at
        made.append(
            {
                "symbol": "AAA",
                "side": "buy",
                "entry_time": opened,
                "exits": [{"time": opened + 60, "reason": "target"}],
                "gross": net,
                "charges": 0,
                "net": net,
            }
        )
    return made


def judged(nets, first=0):
    (variant,) = [v for v in comparison.variants(starting_setup(), "stock") if v.own]
    return comparison.judge(variant, trades(nets, first), DAYS)


def test_every_rule_that_can_start_a_trade_is_tried():
    setup = starting_setup("average_cross")
    setup["entry"]["trigger"]["values"]["fast"] = 9
    before = copy.deepcopy(setup)
    tried = comparison.variants(setup, "stock")
    assert [variant.rule for variant in tried] == RULES
    assert [variant.rule for variant in tried if variant.own] == ["average_cross"]
    for variant in tried:
        assert variant.setup is not None
        assert variant.setup["entry"]["trigger"]["rule"] == variant.rule
        # Only the entry rule differs.
        same = copy.deepcopy(variant.setup)
        same["entry"]["trigger"] = before["entry"]["trigger"]
        assert same == before
    (own,) = [variant for variant in tried if variant.own]
    assert own.setup is not None
    assert own.setup["entry"]["trigger"]["values"]["fast"] == 9
    assert setup == before


def test_a_swing_setup_is_not_tried_with_rules_that_need_the_day():
    tried = comparison.variants(starting_setup("average_cross", "swing"), "swing")
    assert [variant.rule for variant in tried] == [
        rule for rule in RULES if rule not in ("opening_range", "vwap")
    ]


def test_a_rule_that_does_not_fit_the_setup_says_why():
    setup = starting_setup("opening_range")
    setup["exits"]["stop"]["type"] = "range"
    tried = comparison.variants(setup, "stock")
    fits = [variant.rule for variant in tried if variant.setup is not None]
    assert fits == ["opening_range"]
    assert all("opening range" in (variant.problem or "") for variant in tried[1:])


def test_the_last_twenty_of_sixty_days_are_kept_apart():
    row = judged([10] * 60)
    assert (row["earlier"]["trades"], row["latest"]["trades"]) == (40, 20)
    assert row["doubts"] == []


@pytest.mark.parametrize(
    ("nets", "first", "doubts"),
    [
        ([10] * 29, 31, ["few"]),
        ([10] * 30, 30, []),
        ([-1] * 60, 0, ["loses"]),
        ([0] * 60, 0, ["loses"]),
        # Good for 40 days, then not.
        ([10] * 40 + [-10] * 20, 0, ["latest_loses"]),
        # No trade at all in the last 20 days.
        ([10] * 40, 0, ["latest_loses"]),
        # Two trades made all of it.
        ([-1] * 40 + [100, 100] + [-1] * 18, 0, ["lucky"]),
        ([-1] * 40 + [50, 50, 50, 50] + [-1] * 16, 0, []),
        ([500, 1], 58, ["few", "lucky"]),
    ],
)
def test_a_rule_is_doubted_for_each_reason(nets, first, doubts):
    assert judged(nets, first)["doubts"] == doubts


def test_rules_worth_keeping_come_first_then_by_what_they_made():
    rows = [
        {"name": "never", "doubts": ["few", "loses"], "all": {"net": 0, "trades": 0}},
        {"name": "doubted", "doubts": ["few"], "all": {"net": 900, "trades": 3}},
        {"name": "less", "doubts": [], "all": {"net": 10, "trades": 40}},
        {"name": "lost", "doubts": ["loses"], "all": {"net": -5, "trades": 40}},
        {"name": "more", "doubts": [], "all": {"net": 20, "trades": 40}},
    ]
    names = [row["name"] for row in comparison.ranked(rows)]
    assert names == ["more", "less", "doubted", "lost", "never"]
