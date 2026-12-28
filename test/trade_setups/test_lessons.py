"""What finished trades teach, which changes they speak for, and how a change is judged."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from services.trade_setups import improving, lessons
from services.trade_setups.rules import Candles
from services.trade_setups.settings import parse_setup, starting_setup

DAY = 20_000
#: 09:15 IST on the day, in epoch seconds.
OPEN = DAY * 86_400 - 19_800 + 555 * 60
DAYS = list(range(DAY, DAY + 30))


def candles(*rows: tuple[float, float]) -> Candles:
    """Five-minute candles from the opening, each given by its low and high."""
    low, high = np.array(rows, dtype=float).T
    middle = (low + high) / 2
    return Candles(
        time=OPEN + 300 * np.arange(len(rows)),
        open=middle,
        high=high,
        low=low,
        close=middle,
        volume=np.full(len(rows), 100.0),
        minutes=5,
    )


def trade(net: float = -10, *, charges: float = 5, **changes: Any) -> dict[str, Any]:
    """A buy at 100 with its stop loss at 99, closed ten minutes after the opening."""
    reason, price = changes.pop("reason", "stop"), changes.pop("price", 99)
    return {
        "symbol": "AAA",
        "side": "buy",
        "entry_time": OPEN,
        "entry_price": 100,
        "stop": 99,
        "exits": [{"time": OPEN + 600, "price": price, "quantity": 10, "reason": reason}],
        "gross": net + charges,
        "charges": charges,
        "net": net,
        **changes,
    }


@pytest.mark.parametrize(
    ("made", "rows", "lesson"),
    [
        (trade(20, reason="target", price=102), [(100, 102), (100, 102)], "target"),
        (trade(5, reason="trailing_stop", price=101), [(100, 101), (100, 101)], "won"),
        (trade(-2, reason="square_off", price=100.3), [(100, 101), (100, 101)], "charges"),
        # Up by half of the stop loss distance after it was hit, and by less.
        (trade(), [(99.5, 100.1), (99, 100), (99, 100.5)], "came_back"),
        (trade(), [(99.5, 100.1), (99, 100), (99, 100.4)], "wrong_start"),
        # Ahead by half of the stop loss distance before it lost, and by less.
        (trade(), [(99.5, 100.5), (99, 100), (98, 99)], "gave_back"),
        (trade(), [(99.5, 100.4), (99, 100), (98, 99)], "drifted"),
        (trade(), [(99.5, 100.2), (99, 100), (98, 99)], "wrong_start"),
        # A sell gains when the price falls.
        (
            trade(side="sell", stop=101, price=101),
            [(99.5, 100), (100, 101), (101, 102)],
            "gave_back",
        ),
    ],
)
def test_a_trade_teaches_one_lesson(made, rows, lesson):
    assert lessons.study(made, candles(*rows))["lesson"] == lesson


def test_a_trade_is_measured_only_while_it_was_open():
    found = lessons.study(trade(), candles((99.5, 100.3), (99.2, 100.1), (90, 120)))
    assert (found["best_pct"], found["worst_pct"]) == (0.3, -1)
    without = lessons.study(trade(), None)
    assert (without["best_pct"], without["worst_pct"]) == (0, -1)
    assert without["lesson"] == "wrong_start"


def test_the_costliest_lesson_comes_first():
    rows = [
        {"lesson": "won", "net": 30.0},
        {"lesson": "came_back", "net": -10.0},
        {"lesson": "came_back", "net": -15.5},
    ]
    assert lessons.groups(rows) == [
        {"lesson": "came_back", "trades": 2, "net": -25.5},
        {"lesson": "won", "trades": 1, "net": 30},
    ]


def studied(lesson: str, count: int, **changes: Any) -> list[dict[str, Any]]:
    return [
        {**trade(**changes.get("trade", {})), "best_pct": 0.1, "lesson": lesson, **changes}
        for _ in range(count)
    ]


def setup(**exits: dict[str, Any]) -> dict[str, Any]:
    made = starting_setup("average_cross")
    made["entry"]["late"] = True
    for name, values in exits.items():
        made["exits"][name].update(values)
    return parse_setup(made)


def keys(config: dict[str, Any], trades: list[dict[str, Any]], kind: str = "stock") -> list[str]:
    return [each.key for each in lessons.suggest(config, kind, trades)]


def test_stop_losses_the_price_came_back_from_suggest_a_wider_one():
    config = setup(stop={"type": "percent", "value": 1})
    assert "wider_stop" not in keys(config, studied("came_back", 1))
    (wider,) = [
        each
        for each in lessons.suggest(config, "stock", studied("came_back", 2))
        if each.key == "wider_stop"
    ]
    assert wider.title == "Stop loss further away: 1.5 in place of 1"
    assert wider.because.startswith("2 of 2 trades hit the stop loss")
    assert lessons.changed(config, "stock", wider)["exits"]["stop"]["value"] == 1.5
    # The setup it was made from is left as it was.
    assert config["exits"]["stop"]["value"] == 1


def test_gains_given_back_suggest_protecting_them_sooner():
    config = setup(trail={"on": True, "type": "smooth", "start_pct": 4, "distance_pct": 1})
    found = {
        each.key: lessons.changed(config, "stock", each)["exits"]
        for each in lessons.suggest(config, "stock", studied("gave_back", 2, best_pct=1.0))
    }
    assert found["to_entry"]["to_entry"]["after_pct"] == 0.6
    assert found["to_entry"]["to_entry"]["on"] is True
    assert (found["sooner_trail"]["trail"]["start_pct"]) == 0.6
    assert (found["sooner_trail"]["trail"]["distance_pct"]) == 0.3
    # One that already protects them sooner has nothing to change.
    sooner = setup(
        trail={"on": True, "type": "smooth", "start_pct": 0.5, "distance_pct": 0.3},
        to_entry={"on": True, "after_pct": 0.5},
    )
    assert not {"to_entry", "sooner_trail"} & set(
        keys(sooner, studied("gave_back", 2, best_pct=1.0))
    )


def test_a_target_out_of_reach_suggests_one_that_trades_get_to():
    config = setup(target={"on": True, "type": "percent", "value": 5})
    reached = [
        {**row, "best_pct": best}
        for row, best in zip(studied("drifted", 5), (0.5, 0.8, 1.0, 1.5, 2.0), strict=True)
    ]
    (nearer,) = [
        each for each in lessons.suggest(config, "stock", reached) if each.key == "nearer_target"
    ]
    assert lessons.changed(config, "stock", nearer)["exits"]["target"]["value"] == 1.2
    assert "nearer_target" not in keys(config, reached[:4])
    # One target reached in five is enough to leave it.
    assert "nearer_target" not in keys(config, [*reached[:4], *studied("target", 1)])


def test_false_signals_suggest_rules_the_setup_does_not_use_yet():
    config = setup()
    assert [rule["rule"] for rule in config["entry"]["confirmations"]] == ["supertrend"]
    trades = studied("wrong_start", 2)
    assert [key for key in keys(config, trades) if key.startswith("confirm")] == [
        "confirm_adx",
        "confirm_volume",
        "confirm_vwap",
    ]
    (adx,) = [
        each for each in lessons.suggest(config, "stock", trades) if each.key == "confirm_adx"
    ]
    after = lessons.changed(config, "stock", adx)["entry"]["confirmations"]
    assert [rule["rule"] for rule in after] == ["supertrend", "adx"]


def test_an_option_setup_is_not_offered_what_needs_volume():
    config = parse_setup(starting_setup("average_cross", "option"), "option")
    found = keys(config, studied("wrong_start", 4), "option")
    assert "confirm_adx" in found
    assert not {"confirm_volume", "confirm_vwap"} & set(found)


def test_one_side_that_loses_all_of_it_suggests_the_other():
    rows = [
        {**row, "side": side, "net": net}
        for side, net in (("buy", 20), ("sell", -30))
        for row in studied("drifted", 5)
    ]
    assert "only_buy" in keys(setup(), rows)
    assert "only_buy" not in keys(setup(), rows[1:])
    both_lose = [{**row, "net": -5} for row in rows]
    assert not {"only_buy", "only_sell"} & set(keys(setup(), both_lose))


def test_a_first_hour_that_loses_the_most_suggests_a_later_start():
    def at(hour: int, net: float) -> dict[str, Any]:
        entered = DAY * 86_400 - 19_800 + hour * 3600 + 1800
        return {**studied("drifted", 1)[0], "entry_time": entered, "net": net}

    rows = [at(9, -50), at(9, -50), at(9, -50), at(10, 10), at(11, -20)]
    (later,) = [
        each for each in lessons.suggest(setup(), "stock", rows) if each.key == "first_hour"
    ]
    assert lessons.changed(setup(), "stock", later)["times"]["first_entry"] == "10:00"
    assert "first_hour" not in keys(setup(), rows[1:])


def test_charges_larger_than_the_moves_suggest_larger_candles_for_every_rule():
    config = setup()
    assert (config["entry"]["candle"], config["entry"]["confirmations"][0]["candle"]) == (
        "5m",
        "5m",
    )
    costly = studied("charges", 5, trade={"net": -4, "charges": 5})
    (larger,) = [
        each for each in lessons.suggest(config, "stock", costly) if each.key == "larger_candle"
    ]
    entry = lessons.changed(config, "stock", larger)["entry"]
    assert (entry["candle"], entry["confirmations"][0]["candle"]) == ("15m", "15m")
    assert "larger_candle" not in keys(config, costly[:4])


def test_signals_missed_before_the_list_are_offered_only_where_there_is_a_list():
    config = setup()
    config["entry"]["late"] = False
    assert keys(config, []) == ["late"]
    config["entry"].update(stocks="chosen", symbols="SBIN")
    assert keys(config, []) == []


# --- Judging a change -----------------------------------------------------------


def daily(nets: list[float]) -> list[dict[str, Any]]:
    return [{**trade(net), "entry_time": OPEN + at * 86_400} for at, net in enumerate(nets)]


def change(key: str = "wider_stop") -> lessons.Suggestion:
    return lessons.Suggestion(key, key, "because", lambda config: config)


def judged(nets: list[float], own: dict[str, Any] | None = None, key: str = "wider_stop"):
    return improving.judged(change(key), {}, daily(nets), DAYS, own)


def test_changes_are_chosen_from_the_earlier_two_thirds_of_the_days():
    assert len(improving.earlier(daily([1.0] * 30), DAYS)) == 20


@pytest.mark.parametrize(
    ("nets", "better"),
    [
        ([2.0] * 30, True),
        # More in one part only.
        ([2.0] * 20 + [1.0] * 10, False),
        ([1.0] * 20 + [2.0] * 10, False),
        ([1.0] * 30, False),
        ([], False),
    ],
)
def test_a_change_is_better_only_when_both_parts_agree(nets, better):
    own = judged([1.0] * 30)
    assert own["better"] is False
    assert judged(nets, own)["better"] is better


def test_a_change_that_never_trades_is_not_better_than_a_loss():
    assert judged([], judged([-1.0] * 30))["better"] is False


def test_only_changes_that_helped_the_earlier_days_are_joined_one_of_a_kind():
    own = judged([1.0] * 30)
    tried = [
        # The latest days are not looked at when choosing.
        judged([3.0] * 20 + [-9.0] * 10, own, "wider_stop"),
        judged([2.0] * 30, own, "confirm_adx"),
        judged([4.0] * 30, own, "confirm_vwap"),
        judged([0.5] * 20 + [9.0] * 10, own, "nearer_target"),
        judged([2.0] * 30, own, "to_entry"),
        judged([2.5] * 30, own, "sooner_trail"),
    ]
    names = ("wider_stop", "confirm_adx", "confirm_vwap", "nearer_target", "to_entry")
    suggestions = [change(key) for key in (*names, "sooner_trail", "untried")]
    joined = improving.worth_joining(suggestions, tried, own)
    assert [each.key for each in joined] == ["confirm_vwap", "wider_stop", "sooner_trail"]
