"""Settings, signals and the past-day walk of a trade setup."""

import copy
import json

import numpy as np
import pytest

from services.risk import Side
from services.risk.day_limits import (
    DayEnd,
    DayLimits,
    DayState,
    NotNow,
    judge_money,
    trade_closed,
    trade_opened,
    why_not_open,
)
from services.trade_setups import manage, rules, settings, simulate
from services.trade_setups.rules import Candles
from services.trade_setups.settings import SetupError, parse_setup, rule_with, starting_setup

DAY = 20_800
FIELDS = ("time", "open", "high", "low", "close", "volume")
MIDNIGHT = DAY * 86_400 - 19_800


def candles(rows, *, day=DAY, start=9 * 60 + 15, minutes=5):
    """Candles from (open, high, low, close, volume) rows."""
    table = np.array(rows, dtype=float)
    midnight = day * 86_400 - 19_800
    time = np.array([midnight + (start + i * minutes) * 60 for i in range(len(rows))])
    return Candles(
        time=time,
        open=table[:, 0],
        high=table[:, 1],
        low=table[:, 2],
        close=table[:, 3],
        volume=table[:, 4],
        minutes=minutes,
    )


def flat(price, count, volume=100):
    return [(price, price, price, price, volume)] * count


def joined(*parts):
    return Candles(
        minutes=parts[0].minutes,
        **{name: np.concatenate([getattr(part, name) for part in parts]) for name in FIELDS},
    )


def plain_setup(**entry):
    """Opening range alone, no trailing stop, 1% stop, 2% target, Rs 500 at risk."""
    setup = starting_setup()
    setup["entry"]["confirmations"] = []
    setup["entry"].update({"near_limit_pct": 0, **entry})
    setup["exits"]["trail"]["on"] = False
    return setup


# --- Settings ---


def test_starting_setups_pass_their_own_check_after_a_round_trip():
    assert len(settings.starting_setups("stock")) == 2
    for setup in settings.starting_setups("stock").values():
        assert parse_setup(json.loads(json.dumps(setup))) == setup


@pytest.mark.parametrize("key", [k for k, rule in settings.RULES.items() if rule.trigger])
def test_every_rule_with_a_direction_can_start_a_trade_and_close_one(key):
    setup = starting_setup(key)
    setup["exits"]["opposite"] = {"on": True, **rule_with(key)}
    assert parse_setup(setup)["entry"]["trigger"]["rule"] == key


@pytest.mark.parametrize(
    ("path", "value", "words"),
    [
        ("entry.trigger", rule_with("average_cross", fast=50, slow=50), "shorter than the slow"),
        ("entry.trigger", rule_with("adx"), "only confirm"),
        ("entry.trigger", rule_with("opening_range", minutes=7), "multiple of the candle"),
        ("entry.trigger", {"rule": "magic", "values": {}}, "Choose a rule"),
        ("entry.trigger", rule_with("rsi", length=14.5), "whole number"),
        ("entry.trigger", rule_with("rsi", length=True), "needs a number"),
        ("entry.trigger", rule_with("rsi", buy=30, sell=40), "buy level"),
        ("entry.candle", "2m", "must be one of"),
        ("entry.needed", 2, "More confirmations"),
        ("entry.with_nifty", "false", "on or off"),
        ("exits.stop.value", 0, "between"),
        ("exits.stop.value", float("nan"), "needs a number"),
        ("exits.stop.value", "1", "needs a number"),
        ("exits.opposite", {"on": True, **rule_with("volume")}, "no direction"),
        ("exits.partial.parts", [], "1 to 3 parts"),
        (
            "exits.partial.parts",
            [{"at_pct": 2, "share_pct": 40}, {"at_pct": 1, "share_pct": 40}],
            "larger gain",
        ),
        (
            "exits.partial.parts",
            [{"at_pct": 1, "share_pct": 60}, {"at_pct": 2, "share_pct": 40}],
            "less than 100",
        ),
        ("limits.loss.rupees", 0, "between"),
        ("limits.stops.count", 101, "between"),
        ("limits.loss.at_limit", "panic", "must be one of"),
        ("times.last_entry", "15:20", "closed after the last entry"),
        ("times.square_off", "15:26", "between"),
        ("times.first_entry", "9:30", "time such as"),
        ("times.skip_dates", "2027-02-30", "2027-02-30 is not a date"),
        ("times.skip_dates", "1 Feb 2027", "is not a date"),
        ("times.skip_dates", "20270201", "is not a date"),
        ("times.skip_dates", ["2027-02-01"], "needs dates"),
        ("quantity.most_charges_pct", 101, "between"),
    ],
)
def test_a_wrong_setting_is_refused_with_what_to_correct(path, value, words):
    setup = starting_setup()
    *parents, last = path.split(".")
    place = setup
    for part in parents:
        place = place[part]
    assert last in place
    place[last] = value
    with pytest.raises(SetupError, match=words):
        parse_setup(setup)


def _put(setup, path, value):
    *parents, last = path.split(".")
    for part in parents:
        setup = setup[int(part) if part.isdigit() else part]
    setup[last] = value


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"exits.stop.value": None}, "exits.stop.value"),
        ({"exits.target.value": -1}, "exits.target.value"),
        ({"limits.loss.rupees": 0}, "limits.loss.rupees"),
        ({"quantity.capital": 1}, "quantity.capital"),
        ({"times.skip_dates": "soon"}, "times.skip_dates"),
        ({"entry.candle": "2m"}, "entry.candle"),
        ({"entry.trigger": rule_with("rsi", length=0)}, "entry.trigger.values.length"),
        ({"entry.trigger": rule_with("macd", fast=90)}, "entry.trigger.values.fast"),
        ({"entry.trigger": rule_with("adx")}, "entry.trigger.rule"),
        ({"entry.confirmations.0.values.factor": 0}, "entry.confirmations.0.values.factor"),
        ({"entry.candle": "15m"}, "entry.confirmations.0.candle"),
        ({"entry.trigger": rule_with("opening_range", minutes=7)}, "entry.trigger.values.minutes"),
        ({"entry.needed": 4}, "entry.needed"),
        ({"entry.stocks": "chosen"}, "entry.symbols"),
        ({"entry.again": 2}, "limits.per_stock.count"),
        ({"times.last_entry": "09:20"}, "times.last_entry"),
        ({"times.last_entry": "15:20"}, "times.square_off"),
        ({"exits.partial.parts.0.share_pct": 0}, "exits.partial.parts.0.share_pct"),
        (
            {
                "exits.partial.parts": [
                    {"at_pct": 2, "share_pct": 40},
                    {"at_pct": 1, "share_pct": 40},
                ]
            },
            "exits.partial.parts.1.at_pct",
        ),
        ({"exits.opposite": {"on": True, **rule_with("volume")}}, "exits.opposite.rule"),
        ({"quantity.least_value": 900_000}, "quantity.least_value"),
    ],
)
def test_a_refusal_names_the_setting_to_correct(changes, field):
    setup = starting_setup()
    for path, value in changes.items():
        _put(setup, path, value)
    with pytest.raises(SetupError) as refused:
        parse_setup(setup)
    assert refused.value.field == field


@pytest.mark.parametrize("broken", [None, [], {}, {"entry": {}}, {"entry": 1, "exits": 1}])
def test_a_setup_that_is_not_whole_is_refused(broken):
    with pytest.raises(SetupError, match="incomplete"):
        parse_setup(broken)


def test_confirmation_candles_must_be_a_multiple_of_the_triggers():
    setup = starting_setup()
    setup["entry"]["candle"] = "10m"
    setup["entry"]["trigger"] = rule_with("rsi")
    setup["entry"]["confirmations"] = [{**rule_with("supertrend"), "candle": "15m"}]
    with pytest.raises(SetupError, match="multiple"):
        parse_setup(setup)
    setup["entry"]["confirmations"][0]["candle"] = "30m"
    assert parse_setup(setup)


# --- Signals ---


def test_opening_range_breaks_out_once_on_the_first_close_beyond_it():
    c = candles([*flat(100, 2), (100, 102, 99, 101, 1), *flat(102, 1), *flat(102.5, 2)])
    signal = rules.judge(rule_with("opening_range"), c)
    assert signal.up.tolist() == [False, False, False, False, True, True]
    assert signal.turns_up.tolist() == [False, False, False, False, True, False]
    assert not signal.turns_down.any()


def test_opening_range_counts_a_first_candle_already_beyond_it():
    c = candles([*flat(100, 3), *flat(99, 2)])
    assert rules.judge(rule_with("opening_range"), c).turns_down.tolist() == [
        False,
        False,
        False,
        True,
        False,
    ]


def test_opening_range_is_not_guessed_when_the_first_candle_is_missing():
    c = candles([*flat(100, 3), *flat(105, 3)], start=9 * 60 + 20)
    assert not rules.judge(rule_with("opening_range"), c).up.any()


def test_previous_day_levels_come_from_the_day_before_only():
    c = joined(
        candles([(100, 110, 90, 100, 1)] * 2),
        candles([(100, 130, 80, 109, 1), (110, 111, 110, 111, 1)], day=DAY + 1),
    )
    signal = rules.judge(rule_with("previous_day"), c)
    assert signal.turns_up.tolist() == [False, False, False, True]


def test_average_cross_marks_the_candle_the_fast_line_goes_over():
    prices = [100.0] * 60 + [99.0] * 5 + [110.0] * 5
    c = candles([(p, p, p, p, 1) for p in prices])
    signal = rules.judge(rule_with("average_cross", type="sma", fast=2, slow=20), c)
    assert np.flatnonzero(signal.turns_up).tolist() == [65]
    # Equal averages say nothing, so the first fall is the start of a sell.
    assert np.flatnonzero(signal.turns_down).tolist() == [60]


def test_an_average_says_nothing_until_it_has_settled():
    assert np.isnan(rules.average("ema", np.arange(50.0), 50)).all()
    line = rules.average("ema", np.arange(80.0), 50)
    assert np.isnan(line[:50]).all() and not np.isnan(line[50:]).any()


def test_vwap_starts_again_each_day():
    c = joined(
        candles([(200, 200, 200, 200, 1000)] * 3),
        candles([(100, 100, 100, 100, 10), (101, 101, 101, 101, 10)], day=DAY + 1),
    )
    assert rules.judge(rule_with("vwap"), c).turns_up.tolist() == [False] * 4 + [True]


def test_volume_is_compared_with_the_candles_before_it():
    c = candles([*flat(100, 20, 100), *flat(100, 1, 149), *flat(100, 1, 400)])
    signal = rules.judge(rule_with("volume"), c)
    assert np.flatnonzero(signal.up).tolist() == [21]


def test_donchian_leaves_out_the_candle_being_judged():
    c = candles([(100, 101, 99, 100, 1)] * 25 + [(100, 103, 100, 102, 1)])
    assert np.flatnonzero(rules.judge(rule_with("donchian"), c).turns_up).tolist() == [25]


@pytest.mark.parametrize("key", list(settings.RULES))
def test_a_signal_never_uses_a_later_candle(key):
    """Judging the first part of the candles alone must give the same answers."""
    rng = np.random.default_rng(7)
    days = []
    price = 100.0
    for day in range(6):
        rows = []
        for step in rng.normal(-0.02 if day % 2 else 0.05, 0.4, 75):
            after = price + step
            rows.append(
                (
                    price,
                    max(price, after) + 0.1,
                    min(price, after) - 0.1,
                    after,
                    100 + 900 * abs(step),
                )
            )
            price = after
        days.append(candles(rows, day=DAY + day))
    whole = joined(*days)
    cut = 400
    part = Candles(minutes=5, **{name: getattr(whole, name)[:cut] for name in FIELDS})
    full, early = rules.judge(rule_with(key), whole), rules.judge(rule_with(key), part)
    assert full.up.any() and full.down.any()
    for name in ("up", "down", "turns_up", "turns_down"):
        assert getattr(full, name)[:cut].tolist() == getattr(early, name).tolist()


@pytest.mark.parametrize("key", list(settings.RULES))
def test_too_few_candles_give_no_signal(key):
    signal = rules.judge(rule_with(key), candles(flat(100, 2)))
    assert not signal.turns_up.any() and not signal.turns_down.any()


def test_larger_candles_are_used_only_once_finished():
    c = candles([(i, i + 0.5, i - 0.5, i, 1) for i in range(1, 8)])
    grouped, finished = rules.larger(c, 15)
    assert grouped.close.tolist() == [3, 6, 7]
    assert grouped.high.tolist() == [3.5, 6.5, 7.5]
    assert grouped.volume.tolist() == [3, 3, 1]
    assert finished.tolist() == [-1, -1, 0, 0, 0, 1, 1]


def test_some_or_all_confirmations_can_be_needed():
    c = candles([*flat(100, 3), *flat(105, 1)])
    entry = plain_setup()["entry"]
    never = {**rule_with("rsi"), "candle": "5m"}
    always = {**rule_with("vwap"), "candle": "5m"}
    for confirmations, needed, expected in (
        ([], 0, True),
        ([always], 0, True),
        ([always, never], 0, False),
        ([always, never], 1, True),
        ([never], 1, False),
    ):
        entry.update(confirmations=confirmations, needed=needed)
        assert bool(rules.entries(entry, c).buy[3]) is expected


def test_direction_leaves_out_the_other_side():
    c = candles([*flat(100, 3), *flat(95, 1)])
    entry = plain_setup()["entry"]
    assert rules.entries(entry, c).sell.any()
    entry["direction"] = "buy"
    assert not rules.entries(entry, c).sell.any()


# --- Managing a trade ---


NO_LEVELS = manage.Levels()


def opened(setup, side=Side.BUY, price=100.0, levels=NO_LEVELS, money=100_000):
    return manage.open_trade(setup, "ABC", side, price, 570, levels, money)


def test_quantity_comes_from_the_risk_and_is_capped_by_the_money():
    setup = plain_setup()
    # Rs 500 at Rs 1 a share is 500 shares; 20% of Rs 1,00,000 buys 200.
    assert opened(setup).quantity == 200
    setup["quantity"]["risk"] = 150
    assert opened(setup).quantity == 150
    assert opened(setup, money=5_000).quantity == 50
    assert opened(setup, money=99) is manage.NoTrade.TOO_SMALL
    setup["quantity"].update(method="fixed", shares=7)
    assert opened(setup).quantity == 7
    setup["quantity"].update(method="money", money=1_550)
    assert opened(setup).quantity == 15


@pytest.mark.parametrize(
    ("stop", "side", "expected"),
    [
        ({"type": "percent", "value": 1}, Side.BUY, 99),
        ({"type": "percent", "value": 1}, Side.SELL, 101),
        ({"type": "points", "value": 3}, Side.SELL, 103),
        ({"type": "atr", "value": 2}, Side.BUY, 97),
        ({"type": "range", "value": 1}, Side.BUY, 98),
        ({"type": "range", "value": 1}, Side.SELL, 104),
        ({"type": "points", "value": 100}, Side.BUY, None),
    ],
)
def test_stop_loss_is_placed_on_the_losing_side(stop, side, expected):
    levels = manage.Levels(atr=1.5, range_high=104, range_low=98)
    assert manage.stop_price(stop, side, 100.0, levels) == expected


def test_a_stop_that_cannot_be_placed_refuses_the_trade():
    setup = plain_setup()
    setup["exits"]["stop"]["type"] = "atr"
    assert opened(setup) is manage.NoTrade.NO_STOP
    setup["exits"]["stop"]["type"] = "range"
    assert opened(setup, levels=manage.Levels(range_low=101)) is manage.NoTrade.NO_STOP


def test_trailing_stop_starts_after_its_gain_and_never_moves_back():
    setup = plain_setup()
    setup["exits"]["trail"].update(on=True, type="smooth", start_pct=1, distance_pct=0.5)
    trade = opened(setup)
    assert manage.on_price(trade, 100.9, setup["exits"]) == [] and trade.stop == 99
    assert manage.on_price(trade, 101.5, setup["exits"]) == []
    assert trade.stop == pytest.approx(101.0)
    assert manage.on_price(trade, 101.2, setup["exits"]) == []
    assert trade.stop == pytest.approx(101.0)
    (exit_,) = manage.on_price(trade, 100.8, setup["exits"])
    assert exit_.reason is manage.ExitReason.TRAILING_STOP and trade.quantity == 0


def test_stop_moves_to_the_entry_price_and_a_little_beyond_for_a_sell():
    setup = plain_setup()
    setup["exits"]["to_entry"].update(on=True, after_pct=1, extra_pct=0.1)
    trade = opened(setup, Side.SELL)
    manage.on_price(trade, 99.1, setup["exits"])
    assert trade.stop == 101
    manage.on_price(trade, 99.0, setup["exits"])
    assert trade.stop == pytest.approx(99.9)


def test_partial_exit_sells_its_part_once_and_moves_the_stop_to_entry():
    setup = plain_setup()
    setup["exits"]["partial"].update(on=True, parts=[{"at_pct": 1, "share_pct": 50}])
    trade = opened(setup)
    (part,) = manage.on_price(trade, 101.0, setup["exits"])
    assert (part.quantity, part.reason) == (100, manage.ExitReason.PART)
    assert (trade.quantity, trade.stop) == (100, 100)
    assert manage.on_price(trade, 101.0, setup["exits"]) == []
    (rest,) = manage.on_price(trade, 102.0, setup["exits"])
    assert (rest.quantity, rest.reason) == (100, manage.ExitReason.TARGET)


def test_time_limit_closes_only_a_trade_that_has_not_gained_enough():
    setup = plain_setup()
    setup["exits"]["time_limit"].update(on=True, minutes=60, below_pct=0.3)
    trade = opened(setup)
    assert manage.on_candle(trade, 100.0, 629, False, setup["exits"]) is None
    assert manage.on_candle(trade, 100.4, 630, False, setup["exits"]) is None
    assert (
        manage.on_candle(trade, 100.2, 630, False, setup["exits"]) is manage.ExitReason.TIME_LIMIT
    )


def test_opposite_signal_closes_only_when_it_is_on():
    setup = plain_setup()
    trade = opened(setup)
    assert manage.on_candle(trade, 100, 600, True, setup["exits"]) is None
    setup["exits"]["opposite"]["on"] = True
    assert manage.on_candle(trade, 100, 600, True, setup["exits"]) is manage.ExitReason.OPPOSITE
    assert manage.on_candle(trade, 100, 600, False, setup["exits"]) is None


def test_a_line_on_the_wrong_side_of_the_price_does_not_move_the_stop():
    trade = opened(plain_setup())
    manage.follow_line(trade, 100.0, 100.5)
    assert trade.stop == 99
    manage.follow_line(trade, 100.0, 99.6)
    assert trade.stop == 99.6
    manage.follow_line(trade, 100.0, 99.2)
    assert trade.stop == 99.6


# --- The day's limits ---


def closing(state, limits, *nets, by_stop=True, now=600.0):
    for net in nets:
        state = trade_opened(state, "ABC")
        state = trade_closed(state, limits, "ABC", net, by_stop, now)
    return state


def test_three_stop_losses_end_the_day_and_two_do_not():
    limits = DayLimits(stops=3)
    assert closing(DayState(), limits, -1, -1).ended is None
    assert closing(DayState(), limits, -1, -1, -1).ended is DayEnd.STOPS


def test_a_trailing_stop_in_profit_is_not_a_stop_loss_hit():
    state = closing(DayState(), DayLimits(stops=1, wait_minutes=15), 50)
    assert state.ended is None and state.stops == 0
    assert why_not_open(state, DayLimits(wait_minutes=15), "ABC", 601) is None


def test_a_loss_that_was_not_a_stop_counts_only_as_a_losing_trade():
    limits = DayLimits(stops=1, losses_in_row=2)
    state = closing(DayState(), limits, -1, by_stop=False)
    assert state.ended is None and state.stops == 0 and state.losses_in_row == 1
    assert closing(state, limits, -1, by_stop=False).ended is DayEnd.LOSSES_IN_ROW


def test_a_winning_trade_starts_the_row_of_losses_again():
    assert closing(DayState(), DayLimits(losses_in_row=2), -1, 5, -1).ended is None


def test_losses_in_a_row_can_pause_instead_of_ending_the_day():
    limits = DayLimits(losses_in_row=2, pause_minutes=30)
    state = closing(DayState(), limits, -1, -1)
    assert why_not_open(state, limits, "X", 629.9) is NotNow.PAUSED
    assert why_not_open(state, limits, "X", 630) is None


def test_counts_refuse_a_trade_at_the_limit():
    state = trade_opened(trade_opened(DayState(), "A"), "B")
    assert why_not_open(state, DayLimits(trades=2), "C", 600) is DayEnd.TRADES
    assert why_not_open(state, DayLimits(trades=3), "C", 600) is None
    assert why_not_open(state, DayLimits(open_trades=2), "C", 600) is NotNow.OPEN
    assert why_not_open(state, DayLimits(per_symbol=1), "A", 600) is NotNow.PER_STOCK
    assert why_not_open(state, DayLimits(per_symbol=1), "C", 600) is None


def test_the_wait_after_a_stop_loss_covers_that_stock_or_all():
    state = closing(DayState(), DayLimits(), -1)
    every = DayLimits(wait_minutes=15)
    same = DayLimits(wait_minutes=15, wait_any_symbol=False)
    assert why_not_open(state, every, "OTHER", 614) is NotNow.WAIT
    assert why_not_open(state, every, "OTHER", 615) is None
    assert why_not_open(state, same, "OTHER", 601) is None
    assert why_not_open(state, same, "ABC", 601) is NotNow.WAIT


def test_the_days_loss_counts_open_trades_too():
    limits = DayLimits(loss=1500)
    state = closing(DayState(), limits, -1000, by_stop=False)
    assert judge_money(state, limits, -499).ended is None
    assert judge_money(state, limits, -500).ended is DayEnd.LOSS


def test_a_locked_profit_ends_the_day_when_it_falls_back():
    limits = DayLimits(lock_at=2000, lock_keep=1000)
    state = judge_money(DayState(), limits, 1999)
    assert judge_money(state, limits, 900).ended is None
    state = judge_money(state, limits, 2000)
    assert state.ended is None
    assert judge_money(state, limits, 1000).ended is DayEnd.LOCK


# --- Whole days ---


def walk(setup, by_symbol, watched=None, *, worse=0.0, charge=0.0, nifty=None):
    stocks = {
        symbol: simulate.prepare(parse_setup(copy.deepcopy(setup)), c)
        for symbol, c in by_symbol.items()
    }
    run = simulate.Walk(setup, stocks, lambda _action, _value: charge, worse, nifty)
    run.day(DAY, watched or [simulate.Watched(s, "both", 570) for s in by_symbol])
    return run


BREAKOUT = [*flat(100, 3), (100, 102, 100, 102, 1)]


def test_a_signal_is_filled_at_the_next_candles_open():
    run = walk(plain_setup(), {"ABC": candles([*BREAKOUT, (103, 103, 103, 103, 1), *flat(103, 3)])})
    (trade,) = run.trades
    assert trade["entry_price"] == 103
    assert trade["entry_time"] == MIDNIGHT + (9 * 60 + 35) * 60
    assert trade["exits"][0]["reason"] == "square_off"


def test_stop_is_taken_before_target_when_one_candle_reaches_both():
    run = walk(plain_setup(), {"ABC": candles([*BREAKOUT, (100, 110, 90, 100, 1)])})
    (trade,) = run.trades
    assert (trade["exits"][0]["reason"], trade["exits"][0]["price"]) == ("stop", 99)
    assert trade["quantity"] == 200 and trade["net"] == -200


def test_a_gap_past_the_stop_is_filled_at_the_open_not_at_the_stop():
    rows = [*BREAKOUT, *flat(100, 1), (95, 96, 95, 96, 1)]
    (trade,) = walk(plain_setup(), {"ABC": candles(rows)}).trades
    assert trade["exits"][0]["price"] == 95


def test_a_sell_trade_mirrors_a_buy():
    rows = [*flat(100, 3), *flat(99, 1), (100, 100, 97, 98, 1)]
    (trade,) = walk(plain_setup(), {"ABC": candles(rows)}).trades
    assert (trade["side"], trade["exits"][0]["reason"], trade["net"]) == ("sell", "target", 400)


def test_charges_and_a_worse_price_come_off_the_result():
    rows = [*BREAKOUT, *flat(100, 3)]
    (trade,) = walk(plain_setup(), {"ABC": candles(rows)}, worse=0.1, charge=10).trades
    assert trade["entry_price"] == 100.1
    assert trade["exits"][0]["price"] == 99.9
    assert trade["charges"] == 20
    assert trade["net"] == pytest.approx(trade["gross"] - 20)
    assert trade["gross"] < 0


def test_everything_is_closed_at_the_square_off_time():
    rows = [*BREAKOUT, *flat(100, 70)]
    (trade,) = walk(plain_setup(), {"ABC": candles(rows)}).trades
    assert trade["exits"][-1]["time"] == MIDNIGHT + (15 * 60 + 10) * 60


def test_a_partial_exit_and_the_target_can_fill_in_one_candle():
    setup = plain_setup()
    setup["exits"]["partial"].update(on=True, parts=[{"at_pct": 1, "share_pct": 50}])
    (trade,) = walk(setup, {"ABC": candles([*BREAKOUT, (100, 103, 100, 103, 1)])}).trades
    assert [(e["reason"], e["price"], e["quantity"]) for e in trade["exits"]] == [
        ("part", 101, 100),
        ("target", 102, 100),
    ]
    assert trade["net"] == 300


def test_no_entry_after_the_last_entry_time_or_in_the_pause():
    late = [*flat(100, 62), *flat(102, 3)]
    assert walk(plain_setup(), {"ABC": candles(late)}).trades
    assert not walk(plain_setup(), {"ABC": candles([*flat(100, 1), *late])}).trades
    setup = plain_setup()
    setup["times"].update(pause=True, pause_from="09:30", pause_to="09:40")
    assert not walk(setup, {"ABC": candles([*BREAKOUT, *flat(100, 3)])}).trades


def test_a_stock_is_traded_only_on_its_listed_side_and_after_it_joins():
    c = {"ABC": candles([*BREAKOUT, *flat(100, 5)])}
    assert not walk(plain_setup(), c, [simulate.Watched("ABC", "sell", 570)]).trades
    assert not walk(plain_setup(), c, [simulate.Watched("ABC", "buy", 600)]).trades
    assert walk(plain_setup(), c, [simulate.Watched("ABC", "buy", 575)]).trades


def test_only_so_many_trades_open_at_once():
    setup = plain_setup()
    setup["limits"]["open"]["count"] = 2
    c = candles([*BREAKOUT, *flat(100, 5)])
    run = walk(setup, dict.fromkeys("ABC", c))
    assert len(run.trades) == 2
    assert run.missed == {"open": 1}


def test_reaching_the_days_loss_can_close_every_trade():
    setup = plain_setup()
    setup["limits"]["loss"]["rupees"] = 150
    rows = [*BREAKOUT, *flat(100, 1), *flat(99.2, 5)]
    kept = walk(setup, {"ABC": candles(rows)}).trades[0]
    assert kept["exits"][0]["reason"] == "square_off"
    setup["limits"]["loss"]["at_limit"] = "close"
    run = walk(setup, {"ABC": candles(rows)})
    assert run.trades[0]["exits"][0]["reason"] == "day_limit"
    assert run.ended == {DAY: "loss"}


def test_nifty_direction_must_agree_when_asked():
    setup = plain_setup(with_nifty=True)
    c = {"ABC": candles([*BREAKOUT, *flat(100, 3)])}
    at = MIDNIGHT + (9 * 60 + 30) * 60
    assert walk(setup, c, nifty={at: True}).trades
    assert not walk(setup, c, nifty={at: False}).trades
    # NIFTY not known is not a yes.
    assert not walk(setup, c).trades


def test_a_stock_that_ran_too_far_is_skipped():
    before = candles(flat(100, 2), day=DAY - 1)
    c = {"ABC": joined(before, candles([*BREAKOUT, *flat(100, 3)]))}
    assert not walk(plain_setup(most_run_pct=1.9), c).trades
    assert walk(plain_setup(most_run_pct=2.1), c).trades


def test_signals_on_larger_candles_open_when_that_candle_closes():
    setup = plain_setup(candle="15m")
    rows = [*flat(100, 3), *flat(102, 3), *flat(101, 4)]
    (trade,) = walk(setup, {"ABC": candles(rows)}).trades
    assert trade["entry_time"] == MIDNIGHT + (9 * 60 + 45) * 60


def test_a_stop_at_entry_uses_only_candles_before_the_entry():
    setup = plain_setup()
    setup["exits"]["stop"].update(type="atr", value=1, atr_length=2)
    rows = [*[(100, 101, 99, 100, 1)] * 3, (100, 104, 100, 102, 1)]
    calm = candles([*rows, (102, 102, 102, 102, 1), *flat(102, 2)])
    wild = candles([*rows, (102, 150, 102, 102, 1), *flat(102, 2)])
    stops = [walk(setup, {"ABC": c}).trades[0]["stop"] for c in (calm, wild)]
    assert stops[0] == stops[1] < 102


def test_open_trades_leave_less_money_for_the_next():
    setup = plain_setup()
    setup["quantity"].update(capital=30_000, most_in_one_pct=100, risk=200)
    c = candles([*BREAKOUT, *flat(100, 5)])
    # Rs 200 at Rs 1 a share is 200 shares, Rs 20,000; Rs 10,000 is left for the second.
    assert [t["quantity"] for t in walk(setup, {"A": c, "B": c}).trades] == [200, 100]


def test_a_signal_on_a_larger_candle_is_given_once():
    setup = plain_setup(candle="15m")
    setup["limits"]["per_stock"]["count"] = 5
    setup["limits"]["wait"]["on"] = False
    rows = [*flat(100, 3), *flat(102, 3), (102, 102, 90, 102, 1), *flat(102, 8)]
    run = walk(setup, {"ABC": candles(rows)})
    assert len(run.trades) == 1 and run.missed == {}


def test_the_opening_range_is_not_known_until_it_is_over():
    high, low = rules.opening_range(candles([(100, 105, 95, 100, 1)] * 5), 15)
    assert np.isnan(high[:3]).all() and np.isnan(low[:3]).all()
    assert high[3:].tolist() == [105, 105] and low[3:].tolist() == [95, 95]


def test_a_day_that_has_ended_stays_ended():
    limits = DayLimits(loss=100)
    ended = judge_money(DayState(), limits, -100)
    assert judge_money(ended, limits, 500).ended is DayEnd.LOSS
