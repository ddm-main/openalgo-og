"""How a trade may open, how small it may be, and what each daily limit does."""

import copy
import json
import math

import pytest
from test_trade_rules import (
    BREAKOUT,
    DAY,
    MIDNIGHT,
    candles,
    flat,
    joined,
    plain_setup,
)

from services.risk import Side
from services.risk.day_limits import DayEnd, DayState, judge_money
from services.trade_setups import cost, manage, rules, simulate
from services.trade_setups.price_scale import scale_of
from services.trade_setups.settings import (
    SetupError,
    complete,
    parse_setup,
    rule_with,
    starting_setup,
)
from services.trade_setups.today import Today, is_clear, refused_by_day


def walk(setup, by_symbol, *, bands=None, side="both", charge=0.0):
    setup = parse_setup(copy.deepcopy(setup))
    stocks = {symbol: simulate.for_days(setup, c, {DAY}) for symbol, c in by_symbol.items()}
    run = simulate.Walk(setup, stocks, lambda _action, _value: charge, 0, bands=bands)
    run.day(DAY, [simulate.Watched(symbol, side, 555) for symbol in by_symbol])
    return run


# --- Close to the day's price limit --------------------------------------------------


@pytest.mark.parametrize(
    ("price", "band", "clear"),
    [
        (103.8, 5, True),
        # 105 is the highest allowed; one percent of the price below it is 103.96.
        (104.0, 5, False),
        (96.1, 5, True),
        (95.9, 5, False),
        # Outside a 5% band the day must have had the next wider one.
        (107.0, 5, True),
        (109.5, 5, False),
        (150.0, math.inf, True),
        (float("nan"), 5, False),
    ],
)
def test_a_price_near_either_limit_is_not_clear(price, band, clear):
    assert is_clear(price, 100, band, 1) is clear


def test_a_stock_whose_limit_is_not_known_is_refused():
    entry = plain_setup(near_limit_pct=1)["entry"]
    assert refused_by_day(entry, Side.BUY, 101, Today(100)) == "limit_unknown"
    assert refused_by_day(entry, Side.BUY, 101, Today(100, band=5.0)) is None
    assert refused_by_day(entry, Side.SELL, 95.2, Today(100, band=5.0)) == "near_limit"
    assert refused_by_day(entry, Side.BUY, 101, Today(float("nan"), band=5.0)) == "near_limit"
    entry["near_limit_pct"] = 0
    assert refused_by_day(entry, Side.BUY, 104.9, Today(100)) is None


def test_a_past_test_skips_a_signal_near_the_limit():
    before = candles(flat(100, 2), day=DAY - 1)
    c = {"ABC": joined(before, candles([*BREAKOUT, *flat(102, 3)]))}
    setup = plain_setup(near_limit_pct=1)
    assert walk(setup, c, bands={"ABC": 20.0}).trades
    near = walk(setup, c, bands={"ABC": 2.0})
    assert (near.trades, near.missed) == ([], {"near_limit": 1})
    unknown = walk(setup, c, bands={})
    assert (unknown.trades, unknown.missed) == ([], {"limit_unknown": 1})


# --- As soon as the price crosses ----------------------------------------------------


def test_a_crossing_opens_at_the_level_inside_the_candle():
    # The first 15 minutes reach 101; the candle after them runs from 100 to 103.
    rows = [(100, 101, 99, 100, 1)] * 3 + [(100, 103, 100, 103, 1), *flat(103, 3)]
    c = {"ABC": candles(rows)}
    (closed,) = walk(plain_setup(), c).trades
    assert (closed["entry_price"], closed["entry_time"]) == (103, MIDNIGHT + 575 * 60)
    run = walk(plain_setup(when="cross"), c)
    (trade,) = run.trades
    assert (trade["entry_price"], trade["entry_time"]) == (101, MIDNIGHT + 570 * 60)
    assert "crossed" in trade["why"]


def test_a_crossing_can_sell_and_keeps_to_the_side_allowed():
    rows = [(100, 101, 99, 100, 1)] * 3 + [(100, 100, 98.5, 98.5, 1), *flat(98.5, 3)]
    setup = plain_setup(when="cross")
    (trade,) = walk(setup, {"ABC": candles(rows)}).trades
    assert (trade["side"], trade["entry_price"]) == ("sell", 99)
    assert not walk(setup, {"ABC": candles(rows)}, side="buy").trades


def test_a_candle_that_opens_past_the_level_opens_at_its_price():
    rows = [(100, 101, 99, 100, 1)] * 3 + [(102, 103, 102, 103, 1), *flat(103, 3)]
    (trade,) = walk(plain_setup(when="cross"), {"ABC": candles(rows)}).trades
    assert trade["entry_price"] == 102


def test_a_stop_loss_inside_the_crossing_candle_is_taken():
    """The order of prices inside a candle is not known, so the worse one is assumed."""
    rows = [(100, 101, 99, 100, 1)] * 3 + [(100, 103, 99.5, 103, 1), *flat(103, 3)]
    setup = plain_setup(when="cross")
    (trade,) = walk(setup, {"ABC": candles(rows)}).trades
    (exit_,) = trade["exits"]
    assert (exit_["reason"], exit_["price"]) == ("stop", pytest.approx(101 * 0.99))


def test_only_a_rule_with_a_level_can_be_crossed():
    setup = starting_setup("average_cross")
    setup["entry"]["when"] = "cross"
    with pytest.raises(SetupError, match="as soon as the price crosses"):
        parse_setup(setup)


# --- Again after a stop loss ---------------------------------------------------------


def again_setup(times, count=5):
    setup = plain_setup(again=times)
    setup["exits"]["target"]["on"] = False
    setup["limits"]["wait"]["on"] = False
    setup["limits"]["per_stock"]["count"] = count
    return setup


#: Breaks out, falls to its stop loss but stays above the range, and rises again.
STOPPED = [
    *flat(100, 3),
    (100, 103, 100, 103, 1),
    (103, 103, 101.5, 101.5, 1),
    *flat(103, 3),
]


def test_a_stock_is_entered_again_only_as_often_as_allowed():
    c = {"ABC": candles(STOPPED)}
    assert len(walk(again_setup(0), c).trades) == 1
    first, second = walk(again_setup(1), c).trades
    assert first["exits"][0]["reason"] == "stop"
    assert second["entry_time"] > first["exits"][0]["time"]
    assert "again" in second["why"].lower()


def test_a_stock_is_not_entered_again_once_its_rules_no_longer_agree():
    rows = [*STOPPED[:4], (103, 103, 100, 100, 1), *flat(100, 3)]
    assert len(walk(again_setup(1), {"ABC": candles(rows)}).trades) == 1


def test_entering_again_needs_room_in_the_trades_for_one_stock():
    with pytest.raises(SetupError):
        parse_setup(again_setup(2, count=2))
    assert parse_setup(again_setup(2, count=3))


# --- Smallest trade, and money in rupees or percent ----------------------------------


def test_a_trade_smaller_than_the_smallest_is_skipped():
    setup = plain_setup()
    setup["quantity"].update(most_in_one_pct=20, least_value=0)
    c = {"ABC": candles([*BREAKOUT, *flat(100, 3)])}
    (trade,) = walk(setup, c).trades
    assert trade["quantity"] == 200
    setup["quantity"].update(risk=50, least_value=5_000)
    assert walk(setup, c).trades[0]["quantity"] == 50
    setup["quantity"]["risk"] = 49
    run = walk(setup, c)
    assert (run.trades, run.missed) == ([], {"too_little": 1})


def test_the_smallest_trade_must_fit_the_most_in_one_stock():
    setup = plain_setup()
    setup["quantity"]["least_value"] = 20_001
    with pytest.raises(SetupError, match="no trade could open"):
        parse_setup(setup)


def test_risk_and_most_money_can_be_a_percent_or_rupees():
    quantity = parse_setup(plain_setup())["quantity"]
    quantity.update(capital=200_000, method="risk_pct", risk_pct=0.1)
    assert manage.quantity_for(quantity, 100, 99, 1e9) == 200
    quantity.update(most_by="rupees", most_in_one_rupees=15_000)
    assert manage.quantity_for(quantity, 100, 99, 1e9) == 150


def test_a_daily_limit_in_percent_uses_the_setups_capital():
    setup = plain_setup()
    setup["limits"]["profit"].update(on=True, by="percent", percent=1.5)
    setup["limits"]["week"].update(on=True, by="percent", percent=4)
    limits = manage.day_limits(parse_setup(setup)["limits"], 100_000)
    assert limits.profit == 1_500
    assert limits.week_loss == 4_000


# --- What each limit does with open trades -------------------------------------------


def test_each_limit_has_its_own_choice():
    setup = plain_setup()
    setup["limits"]["loss"]["at_limit"] = "close"
    limits = parse_setup(setup)["limits"]
    assert manage.closes_all(limits, manage.DayEnd.LOSS)
    assert not manage.closes_all(limits, manage.DayEnd.PROFIT)
    # A locked profit is there to be taken.
    assert manage.closes_all(limits, manage.DayEnd.LOCK)


def test_a_setup_saved_with_one_choice_keeps_it_for_every_limit():
    old = json.loads(json.dumps(plain_setup()))
    names = [name for name, group in old["limits"].items() if "at_limit" in group]
    assert {"loss", "week", "stops", "losses_in_row", "profit"} <= set(names)
    for name in names:
        del old["limits"][name]["at_limit"]
    old["limits"]["at_limit"] = "close"
    whole = parse_setup(complete(old, "stock"))
    assert "at_limit" not in whole["limits"]
    assert {whole["limits"][name]["at_limit"] for name in names} == {"close"}


# --- What a trade costs --------------------------------------------------------------


def ten_rupees(_action, _value):
    return 10.0


def example(price=500, **quantity):
    setup = plain_setup()
    setup["quantity"].update(quantity)
    return cost.estimate("stock", parse_setup(setup), price, 1, ten_rupees)


def test_a_cost_says_when_most_in_one_stock_lowers_the_risk():
    # Rs 500 at Rs 5 a share is 100 shares, but Rs 20,000 buys only 40.
    found = example()
    assert (found["quantity"], found["value"], found["at_risk"]) == (40, 20_000, 200)
    assert (found["risk_set"], found["held_back"]) == (500, True)
    assert (found["charges"], found["target"], found["charges_pct"]) == (20, 400, 5)
    assert found["large"] is False
    free = example(most_in_one_pct=50)
    assert (free["quantity"], free["at_risk"], free["held_back"]) == (100, 500, False)


def test_large_charges_are_named():
    # 7 shares make Rs 70 at the target; Rs 20 is more than a quarter of it.
    assert example(method="fixed", shares=7)["large"] is True
    # 8 shares make Rs 80, of which Rs 20 is exactly a quarter.
    assert example(method="fixed", shares=8)["large"] is False


def test_a_price_that_would_not_be_traded_says_why():
    assert "too costly" in example(price=25_000)["refused"]
    assert "smaller than the smallest" in example(risk=5, least_value=1_000)["refused"]


def test_a_stop_loss_known_only_on_the_day_is_assumed_and_said():
    setup = plain_setup()
    setup["exits"]["stop"]["type"] = "range"
    found = cost.estimate("stock", parse_setup(setup), 500, 1, ten_rupees)
    assert (found["assumed_stop_pct"], found["at_risk"]) == (1, 200)
    assert setup["exits"]["stop"]["type"] == "range"


def test_an_option_costs_whole_lots():
    setup = starting_setup("opening_range", "option")
    setup["quantity"].update(method="fixed", lots=2)
    found = cost.estimate("option", parse_setup(setup, "option"), 100, 65, ten_rupees)
    assert (found["quantity"], found["value"], found["held_back"]) == (130, 13_000, False)


@pytest.mark.parametrize(
    "change", [{"price": True}, {"price": "5"}, {"price": 0}, {"lot": 1.5}, {"lot": 0}]
)
def test_a_cost_asked_with_a_wrong_number_is_refused(change):
    with pytest.raises(SetupError):
        cost.parse_cost({"config": plain_setup(), "price": 500, **change}, "stock")


# --- Splits --------------------------------------------------------------------------


def nse_day(high, low, close, volume=1000):
    from services.trade_setups.data_check import NseDay

    names = NseDay.__dataclass_fields__
    values = {"high": high, "low": low, "close": close, "volume": volume}
    return NseDay(**{name: values.get(name, 0) for name in names})


@pytest.mark.parametrize(
    ("high", "low", "scale"),
    [
        (100, 90, 1),
        # One for three: the broker's prices are a third of NSE's.
        (300, 270, 1 / 3),
        (150, 135, 2 / 3),
        # The high and the low do not agree, so the prices are wrong, not split.
        (300, 180, 1),
        (102, 91.8, 1),
    ],
)
def test_a_split_is_known_by_its_simple_fraction(high, low, scale):
    day = candles([(95, 100, 90, 95, 10)])
    assert scale_of(day, nse_day(high, low, high)) == pytest.approx(scale)


# --- Charges too large for the trade ---------------------------------------------------


@pytest.mark.parametrize(("most", "opens"), [(0, True), (10, True), (9.9, False)])
def test_a_trade_is_skipped_when_charges_take_too_much_of_its_target(most, opens):
    setup = plain_setup()
    setup["quantity"]["most_charges_pct"] = most
    # 200 shares at Rs 100 make Rs 400 at the target, and pay Rs 20 twice.
    run = walk(setup, {"ABC": candles([*BREAKOUT, *flat(100, 3)])}, charge=20)
    assert (len(run.trades), run.missed) == ((1, {}) if opens else (0, {"charges": 1}))


def test_without_a_target_charges_are_held_against_the_stop_loss():
    setup = plain_setup()
    setup["exits"]["target"]["on"] = False
    c = {"ABC": candles([*BREAKOUT, *flat(100, 3)])}
    # The same Rs 40 is a fifth of the Rs 200 the stop loss would lose.
    setup["quantity"]["most_charges_pct"] = 20
    assert walk(setup, c, charge=20).trades
    setup["quantity"]["most_charges_pct"] = 19
    assert walk(setup, c, charge=20).missed == {"charges": 1}


def test_the_cost_shown_says_the_trade_would_be_skipped():
    assert "more in charges" in example(method="fixed", shares=7, most_charges_pct=25)["refused"]
    assert example(method="fixed", shares=8, most_charges_pct=25)["charges_pct"] == 25


def test_an_option_judged_by_its_index_cannot_be_held_to_its_charges():
    setup = starting_setup("average_cross", "option")
    setup["quantity"]["most_charges_pct"] = 25
    setup["option"]["judge_by"] = "option"
    assert parse_setup(setup, "option")
    setup["option"]["judge_by"] = "index"
    with pytest.raises(SetupError, match="target measured on the option price"):
        parse_setup(setup, "option")


# --- Trades on one side, dates to skip, and the month --------------------------------------


def test_only_so_many_trades_open_on_one_side():
    setup = plain_setup()
    setup["limits"]["same_side"].update(on=True, count=1)
    down = candles([*flat(100, 3), (100, 100, 98, 98, 1), *flat(98, 3)])
    up = candles([*BREAKOUT, *flat(100, 3)])
    run = walk(setup, {"AAA": up, "BBB": up, "CCC": down})
    assert [(trade["symbol"], trade["side"]) for trade in run.trades] == [
        ("AAA", "buy"),
        ("CCC", "sell"),
    ]
    assert run.missed == {"same_side": 1}


def test_no_trade_opens_on_a_date_to_skip():
    c = {"ABC": candles([*BREAKOUT, *flat(100, 3)])}
    setup = plain_setup()
    # Day 20,800 is 13 December 2026.
    setup["times"]["skip_dates"] = "2026-12-13"
    assert walk(setup, c).trades == []
    setup["times"]["skip_dates"] = "2026-12-12, 2026-12-14"
    assert walk(setup, c).trades


def test_dates_to_skip_are_kept_once_and_in_order():
    setup = plain_setup()
    setup["times"]["skip_dates"] = " 2027-04-08,2027-02-01 2027-04-08"
    assert parse_setup(setup)["times"]["skip_dates"] == "2027-02-01, 2027-04-08"


def test_the_months_loss_ends_the_day_and_starts_again_next_month():
    limits = manage.day_limits(parse_setup(with_month(100))["limits"], 100_000)
    state = DayState(realized=-40, month_before=-60)
    assert judge_money(state, limits, 0).ended is DayEnd.MONTH
    assert judge_money(DayState(realized=-40, month_before=-59), limits, 0).ended is None
    run = simulate.Walk(with_month(100), {}, lambda _action, _value: 0.0, 0)
    # The last moment of November and the first of December, in India.
    december = 20_788 * 86_400 - 19_800
    assert run._month_of(december - 1).isoformat() == "2026-11-01"
    assert run._month_of(december).isoformat() == "2026-12-01"


def with_month(rupees):
    setup = plain_setup()
    setup["limits"]["month"].update(on=True, rupees=rupees)
    return setup


def test_a_setup_saved_before_these_settings_trades_as_it_did():
    old = json.loads(json.dumps(plain_setup()))
    del old["quantity"]["most_charges_pct"], old["times"]["skip_dates"]
    del old["limits"]["month"], old["limits"]["same_side"]
    whole = parse_setup(complete(old, "stock"))
    assert whole["quantity"]["most_charges_pct"] == 0
    assert whole["times"]["skip_dates"] == ""
    limits = manage.day_limits(whole["limits"], 100_000)
    assert (limits.month_loss, limits.same_side) == (None, None)


# --- The pivot range and the strong candle ---------------------------------------------


def test_the_pivot_range_comes_from_the_day_before():
    before = candles([(100, 110, 90, 109, 1)], day=DAY - 1)
    day = candles([(103, 103, 103, 103, 1), (107, 107, 107, 107, 1), (99, 99, 99, 99, 1)])
    c = joined(before, day)
    top, bottom = rules.pivot_range(c)
    # The middle is 100 and the pivot 103, so the range runs from 100 to 106.
    assert (top[1], bottom[1]) == (106, 100)
    assert math.isnan(top[0])
    signal = rules.judge(rule_with("pivot_range"), c)
    assert list(signal.up) == [False, False, True, False]
    assert list(signal.down) == [False, False, False, True]


@pytest.mark.parametrize(
    ("candle", "up", "down"),
    [
        ((100, 110, 100, 108), True, False),
        # The nearest quarter of the candle starts at 107.5.
        ((100, 110, 100, 107), False, False),
        # It closed near its high but fell.
        ((110, 110, 100, 108), False, False),
        ((110, 110, 100, 102), False, True),
        ((100, 100, 100, 100), False, False),
    ],
)
def test_a_strong_candle_closes_near_its_end(candle, up, down):
    signal = rules.judge(rule_with("strong_candle"), candles([(*candle, 1)]))
    assert (bool(signal.up[0]), bool(signal.down[0])) == (up, down)


def test_a_strong_candle_can_only_confirm():
    setup = plain_setup()
    setup["entry"]["trigger"] = rule_with("strong_candle")
    with pytest.raises(SetupError, match="only confirm"):
        parse_setup(setup)


# --- The day's list as it changes --------------------------------------------------


def on_list(setup, by_symbol, *watched):
    """A walk over stocks that join the list, and may leave it, during the day."""
    setup = parse_setup(copy.deepcopy(setup))
    stocks = {symbol: simulate.for_days(setup, c, {DAY}) for symbol, c in by_symbol.items()}
    run = simulate.Walk(setup, stocks, lambda _action, _value: 0.0, 0)
    run.day(DAY, [simulate.Watched(symbol, "both", *times) for symbol, *times in watched])
    return run


#: Breaks out of its range in the candle that closes at 9:50.
LATER = [*flat(100, 6), (100, 102, 100, 102, 1), *flat(102, 3)]


def test_a_stock_taken_off_the_list_is_not_bought():
    c = {"ABC": candles(LATER)}
    assert len(on_list(plain_setup(), c, ("ABC", 555, 595)).trades) == 1
    assert on_list(plain_setup(), c, ("ABC", 555, 590)).trades == []


def test_a_stock_already_traded_stays_on_the_list():
    # Stopped out, back above its level, and broken out again after it was taken off.
    rows = [*BREAKOUT, (102, 102, 100, 100, 1), *flat(100, 3), (100, 102, 100, 102, 1)]
    setup = plain_setup()
    setup["limits"]["per_stock"].update(on=False)
    c = {"ABC": candles([*rows, *flat(102, 2)])}
    assert len(on_list(setup, c, ("ABC", 555, 580)).trades) == 2


def test_a_stock_taken_off_makes_room_for_the_next():
    c = {"ABC": candles(flat(100, 10)), "XYZ": candles(LATER)}
    setup = plain_setup(most_stocks=1)
    assert on_list(setup, c, ("ABC", 555), ("XYZ", 555)).trades == []
    (trade,) = on_list(setup, c, ("ABC", 555, 580), ("XYZ", 555)).trades
    assert trade["symbol"] == "XYZ"


def test_only_stocks_that_can_be_watched_are_prepared():
    a, b, c, d = (
        simulate.Watched("A", "buy", 570, 630),
        simulate.Watched("B", "buy", 570),
        simulate.Watched("C", "buy", 570, 690),
        simulate.Watched("D", "buy", 630),
    )
    assert simulate.ever_watched([a, b, c, d], 1) == [a, b]
    assert simulate.ever_watched([a, b, c, d], 2) == [a, b, c, d]
    assert simulate.ever_watched([a, b, c, d], None) == [a, b, c, d]


@pytest.mark.parametrize(
    ("late", "since", "bought"), [(True, 585, 1), (False, 585, 0), (True, 555, 1)]
)
def test_a_signal_from_before_the_stock_was_listed(late, since, bought):
    """It breaks out at 9:35 and joins the list at 9:45."""
    c = {"ABC": candles([*BREAKOUT, *flat(102, 6)])}
    run = on_list(plain_setup(late=late), c, ("ABC", since))
    assert len(run.trades) == bought
    if late and since == 585:
        assert run.trades[0]["entry_time"] == MIDNIGHT + 590 * 60
        assert "listed" in run.trades[0]["why"]


def test_an_earlier_signal_is_taken_once_and_only_while_the_rules_agree():
    setup = plain_setup(late=True)
    gone = {"ABC": candles([*BREAKOUT, *flat(100, 6)])}
    assert on_list(setup, gone, ("ABC", 585)).trades == []
    # Stopped out at once, it is not bought again on the same old signal.
    rows = [*BREAKOUT, *flat(102, 3), (102, 102, 100, 102, 1), *flat(102, 5)]
    assert len(on_list(setup, {"ABC": candles(rows)}, ("ABC", 585)).trades) == 1
