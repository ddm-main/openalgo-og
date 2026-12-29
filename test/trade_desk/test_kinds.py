"""Option and swing setups, the signals read from candles, the ready check and the morning review."""

from __future__ import annotations

import copy
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pytest
from desk_world import SBIN, USER, World, plain, start, trades, words

from database import trade_desk_db as store
from database import trade_setups_db
from services import history_service
from services.risk import Side
from services.stock_filter import scan
from services.stock_filter.clock import IST
from services.trade_desk import checks, contracts, market, review, schedule, settings, signals
from services.trade_desk.contracts import NoContract
from services.trade_desk.market import Price
from services.trade_setups import past_candles
from services.trade_setups.settings import (
    SetupError,
    complete,
    parse_setup,
    rule_with,
    starting_setup,
)

NIFTY = ("NIFTY", "NSE_INDEX")
CALL, PUT = ("NIFTY24DEC2625000CE", "NFO"), ("NIFTY24DEC2625000PE", "NFO")


# --- Options ------------------------------------------------------------------


@pytest.fixture
def options(world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    world.price(25_010, NIFTY)
    world.price(150, CALL)
    world.price(140, PUT)
    monkeypatch.setattr(contracts, "expiries", lambda _index, _today: [date(2026, 12, 24)])
    monkeypatch.setattr(contracts, "contract", lambda _instrument: (0.05, 75))
    monkeypatch.setattr(market, "contract", lambda _instrument: (0.05, 75))
    monkeypatch.setattr(contracts, "prices", market.prices)
    monkeypatch.setattr(
        "services.option_symbol_service.get_available_strikes",
        lambda *_args: [24_900.0, 24_950.0, 25_000.0, 25_050.0, 25_100.0],
    )
    return world


def option_setup(**option: Any) -> dict[str, Any]:
    setup = plain("option")
    setup["exits"]["stop"]["value"] = 20
    setup["exits"]["target"]["value"] = 40
    setup["entry"]["spread_pct"] = 0
    setup["option"].update(option)
    return setup


def option_signal(world: World, run_id: int, side: Side = Side.BUY, **changes: Any) -> None:
    world.signal(run_id, side, 25_010, instrument=NIFTY, **changes)
    world.step()
    world.step()


def test_a_buy_signal_buys_a_call_with_its_stop_on_the_option_price(options):
    run_id = start(options, option_setup(), "option")
    option_signal(options, run_id)
    trade = trades()[0]
    assert (trade["symbol"], trade["action"], trade["held"]) == (CALL[0], "BUY", 75)
    assert trade["state"]["risk"]["stop_price"] == pytest.approx(120)
    options.price(119, CALL)
    options.step()
    options.step()
    assert trades()[0]["exit_reason"] == "stop"
    assert trades()[0]["gross"] == pytest.approx(-31 * 75)


def test_a_sell_signal_buys_a_put_and_never_sells_first(options):
    run_id = start(options, option_setup(), "option")
    option_signal(options, run_id, Side.SELL)
    trade = trades()[0]
    assert (trade["symbol"], trade["action"], trade["side"]) == (PUT[0], "BUY", "SELL")
    # The put gains when it goes up, whatever way the signal pointed.
    assert trade["state"]["risk"]["target_price"] == pytest.approx(196)


def test_an_option_can_be_judged_by_its_index(options):
    setup = option_setup(judge_by="index")
    setup["exits"]["stop"].update(type="points", value=50)
    setup["exits"]["target"].update(type="points", value=100)
    run_id = start(options, setup, "option")
    option_signal(options, run_id, Side.SELL)
    options.price(100, PUT)
    options.step()
    assert trades()[0]["status"] == "open"
    options.price(24_909, NIFTY)
    options.price(180, PUT)
    options.step()
    options.step()
    trade = trades()[0]
    assert (trade["exit_reason"], trade["last_price"]) == ("target", 180)
    assert trade["gross"] == pytest.approx(40 * 75)


def test_an_opposite_signal_can_flip_a_call_into_a_put(options):
    setup = option_setup(flip=True)
    setup["exits"]["opposite"]["on"] = True
    run_id = start(options, setup, "option")
    option_signal(options, run_id)
    option_signal(options, run_id, Side.SELL, against_buy=True)
    options.step()
    first, second = trades()
    assert (first["symbol"], first["exit_reason"]) == (CALL[0], "opposite")
    assert (second["symbol"], second["status"]) == (PUT[0], "open")


def test_part_of_an_option_trade_is_whole_lots(options):
    setup = option_setup()
    setup["quantity"]["lots"] = 3
    setup["exits"]["target"]["on"] = False
    setup["exits"]["partial"].update(
        on=True, stop_to_entry=False, parts=[{"at_pct": 20, "share_pct": 50}]
    )
    run_id = start(options, setup, "option")
    option_signal(options, run_id)
    options.price(181, CALL)
    options.step()
    options.step()
    assert options.sent()[-1] == ("SELL", 75)
    assert trades()[0]["held"] == 150


def test_the_loss_on_open_options_closes_them(options):
    setup = option_setup()
    setup["limits"]["open_loss"].update(on=True, rupees=1000)
    run_id = start(options, setup, "option")
    option_signal(options, run_id)
    options.price(136, CALL)
    options.step()
    options.step()
    options.step()
    assert trades()[0]["exit_reason"] == "day_limit"


def test_the_loss_on_open_options_can_be_a_part_of_their_cost(options):
    setup = option_setup()
    setup["limits"]["open_loss"].update(on=True, by="percent", percent=10)
    run_id = start(options, setup, "option")
    option_signal(options, run_id)
    options.price(135.1, CALL)
    options.step()
    options.step()
    options.step()
    assert trades()[0]["status"] == "open"
    options.price(135, CALL)
    options.step()
    options.step()
    options.step()
    assert trades()[0]["exit_reason"] == "day_limit"


@pytest.mark.parametrize(("risk", "held"), [(4500, 150), (4499, 75), (2250, 75)])
def test_lots_from_the_most_to_lose(options, risk, held):
    # The stop is 20% under 150, so a lot of 75 can lose 2,250 rupees.
    setup = option_setup()
    setup["quantity"].update(method="risk", risk=risk)
    run_id = start(options, setup, "option")
    option_signal(options, run_id)
    assert trades()[0]["held"] == held


@pytest.mark.parametrize(("capital", "held"), [(11_250, [75]), (11_249, [])])
def test_lots_must_fit_in_the_capital(options, capital, held):
    # One lot of 75 at 150 costs 11,250.
    setup = option_setup()
    setup["quantity"]["capital"] = capital
    run_id = start(options, setup, "option")
    option_signal(options, run_id)
    assert [row["held"] for row in trades()] == held


def test_no_lot_is_bought_when_one_could_lose_too_much(options):
    setup = option_setup()
    setup["quantity"].update(method="risk", risk=2249)
    run_id = start(options, setup, "option")
    option_signal(options, run_id)
    assert trades() == []


def test_lots_from_risk_need_a_stop_on_the_option_price():
    setup = option_setup(judge_by="index")
    setup["quantity"]["method"] = "risk"
    with pytest.raises(SetupError, match="measured on the option price"):
        parse_setup(setup, "option")


def test_a_stop_order_for_an_option_carries_a_limit_price(options):
    setup = option_setup()
    setup["exits"]["exchange_stop"].update(on=True, beyond_pct=5)
    run_id = start(options, setup, "option")
    option_signal(options, run_id)
    options.step()
    (order,) = [order for order in options.orders.values() if order["pricetype"] == "SL"]
    assert float(order["trigger_price"]) == pytest.approx(114)
    assert float(order["price"]) == pytest.approx(102.6)


def test_options_are_not_bought_after_the_last_time_on_expiry_day(options):
    run_id = start(options, option_setup(), "option")
    options.now = options.now.replace(hour=13, minute=1)
    option_signal(options, run_id)
    assert trades() == []
    assert "expiry day" in words()[-1]


@pytest.mark.parametrize(
    ("option", "price", "said"),
    [
        ({"premium_max": 100}, Price(150), "outside the prices"),
        ({"premium_min": 200}, Price(150), "outside the prices"),
        ({"min_volume": 10}, Price(150), "traded too little"),
        ({"min_oi": 10}, Price(150), "too little open interest"),
        ({"steps": 9}, Price(150), "no strike that far"),
    ],
)
def test_an_option_that_does_not_fit_is_refused(options, option, price, said):
    options.prices[CALL] = price
    config = option_setup(**option)["option"]
    with pytest.raises(NoContract, match=said):
        contracts.pick(config, Side.BUY, 25_010, options.now, "key")


def test_strikes_count_away_from_the_index_on_each_side(options):
    options.price(90, ("NIFTY24DEC2625050CE", "NFO"))
    options.price(80, ("NIFTY24DEC2624950PE", "NFO"))
    config = option_setup(steps=1)["option"]
    assert contracts.pick(config, Side.BUY, 25_010, options.now, "key").symbol.endswith("25050CE")
    assert contracts.pick(config, Side.SELL, 25_010, options.now, "key").symbol.endswith("24950PE")


def test_the_option_nearest_a_price_is_chosen(options):
    options.price(60, ("NIFTY24DEC2625100CE", "NFO"))
    config = option_setup(strike="premium", premium=70)["option"]
    assert contracts.pick(config, Side.BUY, 25_010, options.now, "key").symbol.endswith("25100CE")


def test_expiry_choices():
    days = [date(2026, 12, 29), date(2027, 1, 5), date(2027, 1, 12), date(2027, 1, 26)]
    assert contracts.choose_expiry("nearest", days) == days[0]
    assert contracts.choose_expiry("next", days) == days[1]
    assert contracts.choose_expiry("month", days) == days[0]
    assert contracts.choose_expiry("month", days[1:]) == days[3]
    with pytest.raises(NoContract):
        contracts.choose_expiry("nearest", [])


def test_partial_exit_needs_two_lots():
    setup = option_setup()
    setup["exits"]["partial"]["on"] = True
    with pytest.raises(SetupError, match="2 lots"):
        parse_setup(setup, "option")


def test_an_option_strategy_trades_its_index_more_than_once_a_day(options):
    setup = option_setup()
    for name, group in starting_setup("average_cross", "option")["limits"].items():
        setup["limits"][name] = {**group}
    setup["limits"]["wait"]["on"] = False
    run_id = start(options, setup, "option")
    for _ in range(2):
        option_signal(options, run_id)
        for _pass in range(2):
            options.step()
        store.ask_change(USER, trades()[-1]["id"], close_asked=True)
        for _pass in range(3):
            options.step()
    assert [row["status"] for row in trades()] == ["closed", "closed"]


@pytest.mark.parametrize("rule", ["vwap", "volume"])
@pytest.mark.parametrize("place", ["trigger", "confirmations", "opposite"])
def test_option_setups_refuse_rules_that_need_volume(rule, place):
    if rule == "volume" and place != "confirmations":
        pytest.skip("Volume can only confirm a trade.")
    setup, used = option_setup(), rule_with(rule)
    if place == "trigger":
        setup["entry"]["trigger"] = used
    elif place == "confirmations":
        setup["entry"]["confirmations"] = [{**used, "candle": "5m"}]
    else:
        setup["exits"]["opposite"] = {"on": True, **used}
    with pytest.raises(SetupError, match="an index does not have"):
        parse_setup(setup, "option")


def test_an_option_strategy_saved_with_settings_since_taken_away_still_works():
    now = parse_setup(option_setup(), "option")
    old = copy.deepcopy(now)
    old["limits"]["per_stock"] = {"on": True, "count": 1}
    old["limits"]["open"] = {"on": True, "count": 3}
    old["limits"]["wait"]["scope"] = "all"
    saved = copy.deepcopy(old)
    assert complete(old, "option") == now
    assert old == saved
    # A stock strategy still has them.
    assert complete(plain())["limits"]["per_stock"] == plain()["limits"]["per_stock"]
    # Anything else that does not belong is refused, not quietly dropped.
    old["limits"]["unknown"] = {}
    with pytest.raises(SetupError):
        parse_setup(complete(old, "option"), "option")


def test_each_kind_starts_with_gains_of_its_own_size():
    first = {
        kind: starting_setup("average_cross", kind)["exits"]["partial"]["parts"][0]["at_pct"]
        for kind in ("stock", "swing", "option")
    }
    assert first == {"stock": 1, "swing": 5, "option": 20}


# --- Swing ------------------------------------------------------------------------


def test_a_swing_trade_is_kept_overnight_and_closes_at_its_stop(world):
    run_id = start(world, plain("swing"), "swing")
    world.signal(run_id, Side.BUY, 100)
    world.step()
    world.step()
    trade = trades()[0]
    assert (trade["product"], trade["status"]) == ("CNC", "open")
    world.step(5 * 3600 + 20 * 60)
    world.now += timedelta(days=4)
    world.step()
    assert trades()[0]["status"] == "open"
    world.price(98.9)
    world.step()
    world.step()
    assert trades()[0]["exit_reason"] == "stop"


def test_a_swing_time_limit_counts_days(world):
    setup = plain("swing")
    setup["exits"]["time_limit"].update(on=True, minutes=3, below_pct=1)
    run_id = start(world, setup, "swing")
    world.signal(run_id, Side.BUY, 100)
    world.step()
    world.step()
    world.now += timedelta(days=1)
    world.signal(run_id, None, 100)
    world.step()
    assert trades()[0]["status"] == "open"
    world.now += timedelta(days=3)
    world.signal(run_id, None, 100)
    world.step()
    world.step()
    assert trades()[0]["exit_reason"] == "time_limit"


def test_shares_missing_from_the_account_are_asked_about_not_counted_as_sold(world):
    run_id = start(world, plain("swing"), "swing")
    world.signal(run_id, Side.BUY, 100)
    world.step()
    world.step()
    world.held[SBIN] = 0
    world.price(98)
    world.step(61)
    assert trades()[0]["status"] == "check"
    assert world.sent() == [("BUY", 100)]


@pytest.mark.parametrize("rule", ["opening_range", "vwap"])
def test_swing_setups_refuse_rules_that_need_candles_within_a_day(rule):
    setup = plain("swing")
    from services.trade_setups.settings import starting_setup

    setup["entry"]["trigger"] = starting_setup(rule)["entry"]["trigger"]
    with pytest.raises(SetupError, match="within the day"):
        parse_setup(setup, "swing")


# --- Signals read from candles --------------------------------------------------------


def rows(day: date, prices: list[float], minutes: int = 5) -> list[dict[str, Any]]:
    begins = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [
        {
            "timestamp": int((begins + timedelta(minutes=at * minutes)).timestamp()),
            **dict.fromkeys(("open", "high", "low", "close"), price),
            "volume": 100,
        }
        for at, price in enumerate(prices)
    ]


@pytest.fixture
def candles(world: World, monkeypatch: pytest.MonkeyPatch) -> dict[str, list[dict[str, Any]]]:
    """A 5/20 average setup's stock: flat for days, then rising through today."""
    from database import stock_filter_db

    stock_filter_db.Base.metadata.create_all(stock_filter_db.engine)
    for table in reversed(trade_setups_db.Base.metadata.sorted_tables):
        trade_setups_db.db_session.execute(table.delete())
    trade_setups_db.db_session.commit()
    past = [row for day in (21, 22, 23) for row in rows(date(2026, 12, day), [100.0] * 75)]
    held = {"SBIN": [*past, *rows(date(2026, 12, 24), [100.0] * 8 + [103.0])]}

    def get_history(symbol: str, _exchange: str, _interval: str, first: str, last: str, **_: Any):
        found = [
            row
            for row in held.get(symbol, [])
            if first <= datetime.fromtimestamp(row["timestamp"], IST).date().isoformat() <= last
        ]
        return True, {"data": found}, 200

    monkeypatch.setattr(history_service, "get_history", get_history)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    return held


def crossing() -> dict[str, Any]:
    setup = plain()
    setup["entry"]["confirmations"] = []
    setup["entry"]["symbols"] = "SBIN"
    setup["entry"]["trigger"]["values"].update(fast=5, slow=20)
    return setup


def test_a_closed_candle_that_crosses_is_a_signal_once(world, candles):
    run_id = start(world, crossing())
    world.now = datetime(2026, 12, 24, 10, 0, 4, tzinfo=IST)
    signals.look(USER, world.now)
    signals.look(USER, world.now + timedelta(seconds=15))
    ((reading,),) = signals.found
    assert (reading.run_id, reading.side, reading.price) == (run_id, Side.BUY, 103)


def test_nothing_is_read_between_candles(world, candles):
    start(world, crossing())
    signals.look(USER, datetime(2026, 12, 24, 10, 2, 4, tzinfo=IST))
    assert not signals.found


def test_a_candle_the_broker_has_not_sent_yet_is_not_judged_and_is_read_later(world, candles):
    run_id = start(world, crossing())
    late = candles["SBIN"].pop()
    moment = datetime(2026, 12, 24, 10, 0, 4, tzinfo=IST)
    signals.look(USER, moment)
    assert not signals.found
    run = store.get_run(run_id)
    assert run is not None and "no fresh candles for 1 of 1" in run["note"]
    candles["SBIN"].append(late)
    signals.look(USER, moment + timedelta(seconds=15))
    assert [reading.side for (reading,) in signals.found] == [Side.BUY]
    run = store.get_run(run_id)
    assert run is not None and run["note"] == ""


def test_the_candle_still_forming_is_left_out(world, candles):
    start(world, crossing())
    candles["SBIN"] += rows(date(2026, 12, 24), [0.0] * 9 + [50.0])[-1:]
    signals.look(USER, datetime(2026, 12, 24, 10, 0, 4, tzinfo=IST))
    assert [reading.price for (reading,) in signals.found] == [103]


def test_a_day_the_setup_does_not_trade_is_skipped(world, candles):
    setup = crossing()
    setup["times"]["thu"] = False
    start(world, setup)
    signals.look(USER, datetime(2026, 12, 24, 10, 0, 4, tzinfo=IST))
    assert not signals.found


def test_outside_the_entry_times_a_stock_is_not_opened(world, candles):
    setup = crossing()
    setup["times"]["last_entry"] = "09:55"
    start(world, setup)
    signals.look(USER, datetime(2026, 12, 24, 10, 0, 4, tzinfo=IST))
    assert [reading.side for (reading,) in signals.found] == [None]


def test_a_swing_setup_reads_the_last_finished_day_once_in_the_morning(world, monkeypatch):
    times = [
        int(datetime(2026, 12, 23, 9, 15, tzinfo=IST).timestamp()) - 86_400 * back
        for back in range(80)
    ][::-1]
    prices = np.array([100.0] * 79 + [110.0])
    made = past_candles.Candles(
        time=np.array(times),
        open=prices,
        high=prices,
        low=prices,
        close=prices,
        volume=np.ones(80),
        minutes=past_candles.WHOLE_DAY,
    )
    monkeypatch.setattr(past_candles, "load", lambda *_args: made)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    setup = plain("swing")
    setup["entry"].update(symbols="SBIN", confirmations=[], most_run_pct=0)
    start(world, setup, "swing")
    signals.look(USER, datetime(2026, 12, 24, 9, 19, 4, tzinfo=IST))
    assert not signals.found
    signals.look(USER, datetime(2026, 12, 24, 9, 20, 4, tzinfo=IST))
    signals.look(USER, datetime(2026, 12, 24, 9, 21, 4, tzinfo=IST))
    assert [reading.side for (reading,) in signals.found] == [Side.BUY]


# --- The ready check ---------------------------------------------------------------------


@pytest.fixture
def ready(world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    world.price(25_000, NIFTY)
    monkeypatch.setattr(checks, "resolve_session", lambda _key: ("token", "kotak", "A1", None))
    monkeypatch.setattr(scan, "listed_symbols", lambda *_args: frozenset({"SBIN", "INFY"}))
    money = {"data": {"availablecash": "2000000"}}
    monkeypatch.setattr(
        "services.sandbox_service.sandbox_get_funds", lambda *_args: (True, money, 200)
    )
    monkeypatch.setattr(
        "services.funds_service.get_funds_with_auth", lambda *_args: (True, money, 200)
    )
    return world


def asked(world: World, setup: dict[str, Any], mode: str = "sandbox") -> checks.Asked:
    return checks.Asked(USER, "stock", 1, setup, mode, world.now, "key")


def failed(found: list[checks.Check]) -> list[str]:
    return [check.label for check in found if check.needed and not check.ok]


def test_a_good_setup_is_ready_for_the_sandbox(ready):
    assert failed(checks.run_checks(asked(ready, plain()))) == []


def test_each_missing_thing_is_named(ready, monkeypatch):
    monkeypatch.setattr(checks, "resolve_session", lambda _key: (None, None, None, "expired"))
    ready.prices.clear()
    setup = plain()
    setup["entry"]["symbols"] = "SBIM"
    setup["times"]["square_off"] = "15:20"
    setup["quantity"]["capital"] = 5_000_000
    assert failed(checks.run_checks(asked(ready, setup))) == [
        "Broker",
        "Live prices",
        "Stocks",
        "Money",
        "Closing time",
    ]


def test_a_check_that_breaks_counts_as_failed(ready, monkeypatch):
    def broken(*_args: Any) -> None:
        raise RuntimeError("down")

    monkeypatch.setattr(market, "prices", broken)
    assert failed(checks.run_checks(asked(ready, plain()))) == ["Prices"]


def test_live_needs_its_switch_ten_sandbox_days_and_a_stop_order(ready, monkeypatch):
    assert failed(checks.run_checks(asked(ready, plain(), "live"))) == [
        "Live allowed",
        "Sandbox days",
        "Sandbox profit",
        "Stop order at the exchange",
    ]
    settings.save(USER, {**settings.START, "live_stock": True}, ready.now.date())
    monkeypatch.setattr(store, "days_traded", lambda *_args: 10)
    monkeypatch.setattr(store, "net_between", lambda *_args: 1.0)
    setup = plain()
    setup["exits"]["exchange_stop"]["on"] = True
    assert failed(checks.run_checks(asked(ready, setup, "live"))) == []


@pytest.mark.parametrize(
    ("days", "made", "change", "missing"),
    [
        (9, 500.0, {}, ["Sandbox days"]),
        (9, 500.0, {"live_days": 9}, []),
        (10, -500.0, {}, ["Sandbox profit"]),
        # Nothing made is not a profit.
        (10, 0.0, {}, ["Sandbox profit"]),
        (10, -500.0, {"live_profit": False}, []),
    ],
)
def test_live_needs_the_days_and_the_profit_the_trader_set(
    ready, monkeypatch, days, made, change, missing
):
    settings.save(USER, {**settings.START, "live_stock": True, **change}, ready.now.date())
    monkeypatch.setattr(store, "days_traded", lambda *_args: days)
    monkeypatch.setattr(store, "net_between", lambda *_args: made)
    setup = plain()
    setup["exits"]["exchange_stop"]["on"] = True
    assert failed(checks.run_checks(asked(ready, setup, "live"))) == missing


@pytest.mark.parametrize("days", [0, 251, 10.0, True, "10", None])
def test_wrong_sandbox_days_are_refused(days):
    with pytest.raises(SetupError, match="Sandbox days"):
        settings.parse({**settings.START, "live_days": days})


def test_live_is_off_until_the_trader_turns_it_on():
    assert not any(
        settings.live_allowed(settings.START, kind) for kind in ("stock", "swing", "option")
    )


def test_sandbox_days_are_counted_once_each(world):
    run_id = start(world, plain())
    for price in (98, 98):
        world.price(100)
        world.signal(run_id, Side.BUY, 100)
        world.step()
        world.step()
        world.price(price)
        world.step()
        world.step()
    run = store.get_run(run_id)
    assert run is not None
    assert store.days_traded(USER, run["setup_id"], "sandbox") == 1
    assert store.days_traded(USER, run["setup_id"], "live") == 0


# --- The morning review -------------------------------------------------------------------


def test_the_review_says_exit_or_keep_and_why(world, monkeypatch):
    start_id = start(world, plain())
    world.signal(start_id, Side.BUY, 100)
    world.step()
    world.step()
    held = [
        {"symbol": "SBIN", "exchange": "NSE", "product": "MIS", "quantity": 100, "ltp": 98},
        {"symbol": "INFY", "exchange": "NSE", "product": "CNC", "quantity": 5, "ltp": 1500},
        {"symbol": "TCS", "exchange": "NSE", "product": "CNC", "quantity": 5, "ltp": 3000},
        {"symbol": "X24DEC26FUT", "exchange": "NFO", "product": "NRML", "quantity": 5, "ltp": 9},
    ]
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(
        review, "_positions", lambda mode, _key: held if mode == "sandbox" else None
    )
    monkeypatch.setattr(review.carrying, "daily_up", lambda symbol, *_args: symbol == "INFY")
    settings.save(USER, {**settings.START, "review_exit": True}, world.now.date())
    review.run_review(USER, world.now)
    found = store.get_review(USER)
    assert found is not None
    assert [(row["symbol"], row["advice"]) for row in found["result"]["rows"]] == [
        ("SBIN", "exit"),
        ("INFY", "keep"),
        ("TCS", "exit"),
        ("X24DEC26FUT", "unknown"),
    ]
    assert found["result"]["unread"] == ["live"]
    # Only this section's own trade is closed; the trader's own shares are left alone.
    assert trades()[0]["close_asked"] is True
    world.step()
    assert world.sent()[-1] == ("SELL", 100)
    assert len(world.sent()) == 2


def test_the_review_sells_nothing_unless_asked(world, monkeypatch):
    run_id = start(world, plain())
    world.signal(run_id, Side.BUY, 100)
    world.step()
    world.step()
    held = [{"symbol": "SBIN", "exchange": "NSE", "product": "MIS", "quantity": 100, "ltp": 90}]
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(review, "_positions", lambda *_args: held)
    review.run_review(USER, world.now)
    assert trades()[0]["close_asked"] is False


def test_a_review_made_before_the_broker_login_is_made_again_after_it(world, monkeypatch):
    unread, made = ["live"], []
    monkeypatch.setattr(schedule, "now_ist", lambda: world.now)
    monkeypatch.setattr(schedule, "is_trading_day", lambda _day: True)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")

    def positions(mode, _key):
        if mode == "sandbox":
            made.append(world.now.strftime("%H:%M"))
        return None if mode in unread else []

    monkeypatch.setattr(review, "_positions", positions)
    settings.save(USER, dict(settings.START), world.now.date())

    def pass_minutes(count):
        for _ in range(count):
            schedule.review_tick()
            world.now += timedelta(minutes=1)

    world.now = world.now.replace(hour=9, minute=20)
    pass_minutes(11)
    assert made == ["09:20", "09:25", "09:30"]
    said = [text for text in words() if text.startswith("Morning review")]
    assert len(said) == 1 and "Live positions could not be read" in said[0]
    unread.clear()
    pass_minutes(15)
    # Everything was read, so once is enough.
    assert made[3:] == ["09:35"]
    said = [text for text in words() if text.startswith("Morning review")]
    assert len(said) == 2 and "could not be read" not in said[1]


@pytest.mark.parametrize(("clock", "made"), [((14, 8), True), ((15, 29), True), ((15, 30), False)])
def test_a_computer_started_late_still_reviews_until_the_market_closes(
    world, monkeypatch, clock, made
):
    monkeypatch.setattr(schedule, "now_ist", lambda: world.now)
    monkeypatch.setattr(schedule, "is_trading_day", lambda _day: True)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(review, "_positions", lambda *_args: [])
    settings.save(USER, dict(settings.START), world.now.date())
    world.now = world.now.replace(hour=clock[0], minute=clock[1])
    schedule.review_tick()
    assert (store.get_review(USER) is not None) is made


def test_a_review_that_breaks_is_told_once_a_morning(world, monkeypatch):
    monkeypatch.setattr(schedule, "now_ist", lambda: world.now)
    monkeypatch.setattr(schedule, "is_trading_day", lambda _day: True)

    def broken(*_args):
        raise RuntimeError("no")

    monkeypatch.setattr(review, "run_review", broken)
    settings.save(USER, dict(settings.START), world.now.date())
    world.now = world.now.replace(hour=9, minute=20)
    for _ in range(3):
        schedule.review_tick()
        world.now += timedelta(minutes=5)
    assert len([text for text in words() if "review could not be made" in text]) == 1


def test_what_stopped_setups_read_is_dropped_after_a_while():
    now = datetime(2026, 12, 24, 10, 0, tzinfo=IST)
    kept, dropped = now - timedelta(days=14), now - timedelta(days=16)
    signals._read[1, SBIN] = int(kept.timestamp())
    signals._read[2, SBIN] = int(dropped.timestamp())
    signals._forget_old(now)
    assert list(signals._read) == [(1, SBIN)]
