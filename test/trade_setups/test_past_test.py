"""Past tests from start to stored result, with a broker and NSE figures the test sets."""

import copy
import dataclasses
from datetime import date, datetime, timedelta

import numpy as np
import pytest
from flask import Flask

from blueprints.trade_setups import trade_setups_bp
from database import stock_filter_db, trade_desk_db, trade_setups_db
from services import history_service
from services.stock_filter import filters, nse_daily, scan
from services.stock_filter.clock import IST
from services.trade_desk import settings as desk_settings
from services.trade_setups import day_lists, past_candles, past_test, results, simulate
from services.trade_setups import request as wanted
from services.trade_setups.data_check import NseDay, check_day
from services.trade_setups.settings import (
    SetupError,
    complete,
    minutes_of,
    parse_setup,
    starting_setup,
    starting_setups,
)
from utils.trading_calendar import prev_trading_day

LAST = date(2026, 12, 24)
NOW = datetime(2026, 12, 25, 12, tzinfo=IST)
STAMP = datetime(2026, 12, 25, 12)


@pytest.fixture(autouse=True)
def empty_tables():
    for module in (stock_filter_db, trade_setups_db, trade_desk_db):
        module.Base.metadata.create_all(module.engine)
        for table in reversed(module.Base.metadata.sorted_tables):
            module.db_session.execute(table.delete())
        module.db_session.commit()
    yield
    for module in (stock_filter_db, trade_setups_db, trade_desk_db):
        module.db_session.remove()


def day_rows(day, prices, volume=100, minutes=5):
    """A day of candles, each opening and closing at one price."""
    start = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [
        {
            "timestamp": int((start + timedelta(minutes=i * minutes)).timestamp()),
            **dict.fromkeys(("open", "high", "low", "close"), price),
            "volume": volume,
        }
        for i, price in enumerate(prices)
    ]


class Broker:
    """Answers history requests from set candles and notes what was asked."""

    def __init__(self):
        self.rows = {}
        self.asked = []
        self.logged_in = True

    def get_history(self, symbol, exchange, interval, start, end, **_kwargs):
        self.asked.append((symbol, interval, start, end))
        if not self.logged_in:
            return False, {"message": "Invalid openalgo apikey"}, 403
        if symbol not in self.rows:
            return False, {"message": "none"}, 500
        # Set in 5-minute candles; a request for smaller ones gets each cut into five.
        cut = 5 if interval == "1m" else 1
        rows = [
            {**row, "timestamp": row["timestamp"] + part * 60, "volume": row["volume"] / cut}
            for row in self.rows[symbol]
            for part in range(cut)
            if start <= datetime.fromtimestamp(row["timestamp"], IST).date().isoformat() <= end
        ]
        return True, {"data": rows}, 200


def no_nse_file(_day):
    raise nse_daily.NotPublished("NSE's file is not out yet.")


@pytest.fixture
def broker(monkeypatch):
    fake = Broker()
    monkeypatch.setattr(history_service, "get_history", fake.get_history)
    monkeypatch.setattr(past_test, "now_ist", lambda: NOW)
    monkeypatch.setattr(wanted, "now_ist", lambda: NOW)
    monkeypatch.setattr(past_candles, "now_ist", lambda: NOW)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(nse_daily, "fetch_file", no_nse_file)
    monkeypatch.setattr(
        scan, "listed_symbols", lambda _exchange, _column: frozenset({"AAA", "BBB"})
    )
    return fake


def breakout_setup():
    setup = starting_setup()
    setup["entry"]["confirmations"] = []
    setup["exits"]["trail"]["on"] = False
    setup["entry"]["near_limit_pct"] = 0
    return setup


def ask(**changes):
    raw = {"days": 2, "symbols": ["AAA"], "worse_pct": 0, **changes}
    return wanted.parse_request(raw, {"A": parse_setup(breakout_setup())})


def begin(request=None):
    test_id = trade_setups_db.begin_test("me", request.to_dict() if request else {}, STAMP)
    assert test_id is not None
    return test_id


def stored_test(test_id):
    test = trade_setups_db.get_test("me", test_id)
    assert test is not None
    return test


def stored_setup(setup_id, user="me"):
    setup = trade_setups_db.get_setup(user, setup_id)
    assert setup is not None
    return setup


def loaded(symbol, first, last):
    candles = past_candles.load(("NSE", symbol, 5), first, last, "key")
    assert candles is not None
    return candles


def run(request):
    test_id = begin(request)
    past_test.run(test_id, "me", request)
    return stored_test(test_id)


UP_DAY = [100, 100, 100, 101, 101, 102.5, *[103.5] * 69]


def test_chosen_stocks_are_traded_and_the_result_is_stored(broker):
    before = prev_trading_day(LAST)
    broker.rows["AAA"] = day_rows(before, [100] * 75) + day_rows(LAST, UP_DAY)
    test = run(ask())
    assert (test["status"], test["problem"]) == ("done", None)
    # Trades are judged minute by minute, whatever candle the setup reads its signals from.
    assert {interval for _symbol, interval, *_dates in broker.asked} == {"1m"}
    (setup,) = test["result"]["setups"]
    (trade,) = setup["trades"]
    assert trade["entry_price"] == 101
    assert trade["exits"][0]["reason"] == "target"
    assert trade["charges"] > 0
    assert setup["all"]["net"] == trade["net"] < trade["gross"]
    assert [row["date"] for row in setup["days"]] == [before.isoformat(), LAST.isoformat()]
    assert [row["trades"] for row in setup["days"]] == [0, 1]
    assert setup["latest_from"] == LAST.isoformat()


def test_saved_candles_are_not_downloaded_again(broker):
    broker.rows["AAA"] = day_rows(LAST, UP_DAY)
    run(ask(days=1))
    assert len(broker.asked) == 1
    assert run(ask(days=1))["status"] == "done"
    assert len(broker.asked) == 1
    # Two more days need only the dates before what is saved.
    run(ask(days=3))
    first = LAST - timedelta(days=past_test.WARM_UP_DAYS)
    assert len(broker.asked) == 2
    assert broker.asked[1][3] == (first - timedelta(days=1)).isoformat()


def test_saved_candles_are_replaced_after_a_split(broker):
    before = prev_trading_day(LAST)
    broker.rows["AAA"] = day_rows(before, [100] * 3)
    loaded("AAA", before, before)
    broker.rows["AAA"] = day_rows(before, [50] * 3) + day_rows(LAST, [50] * 3)
    stock_filter_db.db_session.add(
        stock_filter_db.NsePriceChange(symbol="AAA", ex_date=LAST, purpose="BONUS 1:1")
    )
    stock_filter_db.db_session.commit()
    assert loaded("AAA", before, LAST).close.tolist() == [50] * 6


def test_broken_candles_are_left_out():
    good = day_rows(LAST, [100, 101])
    early = [{**good[0], "timestamp": good[0]["timestamp"] - 600}]
    bad = [{**good[1], "timestamp": good[1]["timestamp"] + 300, "low": float("nan")}]
    zero = [{**good[1], "timestamp": good[1]["timestamp"] + 600, "open": 0}]
    candles = past_candles.clean([good[1], *early, good[0], good[0], *bad, *zero], 5)
    assert candles.close.tolist() == [100, 101]
    assert len(past_candles.clean([], 5)) == 0


class Later:
    """Stands in for the scheduler: keeps each job until the test runs it."""

    def __init__(self):
        self.jobs = []

    def start(self):
        return self

    def add_job(self, job, *, trigger, args, **_kwargs):
        self.jobs.append((job, trigger.run_date, args))

    def run_next(self):
        job, _at, args = self.jobs.pop(0)
        job(*args)


@pytest.fixture
def later(monkeypatch):
    scheduler = Later()
    monkeypatch.setattr("services.strategy_module.scheduler.start", scheduler.start)
    return scheduler


def test_a_test_waits_for_the_broker_and_goes_on_without_asking_twice(broker, later, monkeypatch):
    broker.rows = {"AAA": day_rows(LAST, UP_DAY), "BBB": day_rows(LAST, UP_DAY)}
    answer = broker.get_history

    def logged_out_after_one(symbol, *args, **kwargs):
        broker.logged_in = symbol == "AAA"
        return answer(symbol, *args, **kwargs)

    monkeypatch.setattr(history_service, "get_history", logged_out_after_one)
    test = run(ask(days=1, symbols=["AAA", "BBB"]))
    assert test["status"] == "running" and "Log in and it goes on" in test["stage"]
    ((_job, at, _args),) = later.jobs
    assert at == NOW + timedelta(minutes=10)
    monkeypatch.setattr(history_service, "get_history", answer)
    broker.logged_in = True
    later.run_next()
    assert stored_test(test["id"])["status"] == "done"
    assert [symbol for symbol, *_rest in broker.asked] == ["AAA", "BBB", "BBB"]


def test_a_test_gives_up_when_the_broker_never_comes_back(broker, later):
    broker.logged_in = False
    request = ask()
    test_id = begin(request)
    past_test.run(test_id, "me", request, past_test._MOST_TRIES)
    test = stored_test(test_id)
    assert test["status"] == "failed" and "Log in" in test["problem"]
    assert later.jobs == []


def test_a_stopped_test_does_not_wait_for_the_broker(broker, later, monkeypatch):
    broker.logged_in = False
    request = ask()
    test_id = begin(request)
    answer = broker.get_history

    def stopped_while_asking(*args, **kwargs):
        assert trade_setups_db.stop_test("me", test_id, STAMP)
        return answer(*args, **kwargs)

    monkeypatch.setattr(history_service, "get_history", stopped_while_asking)
    past_test.run(test_id, "me", request)
    assert stored_test(test_id)["status"] == "stopped" and later.jobs == []


def test_a_test_goes_on_after_a_restart_until_it_was_cut_off_too_often(broker, later):
    broker.rows["AAA"] = day_rows(LAST, UP_DAY)
    test_id = begin(ask(days=1))
    for _ in range(past_test._MOST_RESTARTS):
        past_test.go_on_after_restart()
    assert len(later.jobs) == past_test._MOST_RESTARTS
    assert stored_test(test_id)["status"] == "running"
    # What was asked comes back exactly.
    assert later.jobs[0][2][2] == ask(days=1)
    past_test.go_on_after_restart()
    test = stored_test(test_id)
    assert test["status"] == "failed" and "restarted" in test["problem"]
    assert len(later.jobs) == past_test._MOST_RESTARTS


def test_a_test_that_cannot_be_read_after_a_restart_ends(later):
    test_id = begin()
    past_test.go_on_after_restart()
    assert stored_test(test_id)["status"] == "failed" and later.jobs == []


def test_a_named_stock_without_prices_is_left_out_and_said(broker):
    broker.rows["AAA"] = day_rows(LAST, UP_DAY)
    test = run(ask(symbols=["AAA", "BBB"]))
    assert test["problem"] is None
    checks = test["result"]["checks"]
    assert (checks["no_prices"], checks["no_prices_count"]) == (["BBB"], 1)
    # Asked once more at the end, in case the broker only failed for a moment.
    assert [symbol for symbol, *_rest in broker.asked] == ["AAA", "BBB", "BBB"]


def test_a_test_missing_most_stocks_is_refused_not_shown_as_a_result(broker):
    test = run(ask(symbols=["AAA", "BBB"]))
    assert test["status"] == "failed" and "2 of 2 stocks" in test["problem"]
    assert test["result"] is None


def test_an_unknown_stock_is_named(broker):
    test = run(ask(symbols=["ZZZ"]))
    assert "ZZZ" in test["problem"] and broker.asked == []


def test_a_stopped_test_stores_no_result(broker):
    broker.rows["AAA"] = day_rows(LAST, UP_DAY)
    request = ask()
    test_id = begin(request)
    assert trade_setups_db.stop_test("me", test_id, STAMP)
    past_test.run(test_id, "me", request)
    test = stored_test(test_id)
    assert (test["status"], test["result"]) == ("stopped", None)


def test_a_test_ends_at_once_when_openalgo_stops_and_is_kept_for_its_next_start(
    broker, monkeypatch
):
    broker.rows["AAA"] = day_rows(LAST, UP_DAY)
    monkeypatch.setattr(past_test.stream_registry, "should_stop", lambda: True)
    test = run(ask())
    assert (test["status"], test["result"]) == ("running", None)
    assert broker.asked == []


def test_only_one_test_runs_at_a_time():
    first = begin()
    assert trade_setups_db.begin_test("me", {}, STAMP) is None
    trade_setups_db.finish_test(first, "failed", STAMP, problem="Cut off.")
    assert stored_test(first)["status"] == "failed"
    assert trade_setups_db.begin_test("me", {}, STAMP) is not None


# --- The day's list ----------------------------------------------------------


def nse_share(symbol, **changes):
    return {
        "symbol": symbol,
        "name": symbol,
        "previous_close": 100.0,
        "open": 100.0,
        "close": 100.0,
        "volume": 1000,
        "traded_value": 20.0 * filters.CRORE,
        "high_52w": 200.0,
        "low_52w": 10.0,
        "market_cap": 2000.0 * filters.CRORE,
        **changes,
    }


def test_the_filters_pick_the_stocks_a_scan_would_have(broker):
    """AAA passes at 9:30, BBB at 10:30 only, and neither because of a later price."""
    day = LAST
    for _ in range(32):
        stock_filter_db.save_day(
            day,
            [nse_share("AAA"), nse_share("BBB"), nse_share("CCC")],
            STAMP,
            ranges={"AAA": (107, 100), "BBB": (106, 100), "CCC": (104, 100)},
        )
        day = prev_trading_day(day)
    stock_filter_db.save_day(
        LAST,
        [nse_share("AAA", close=110.0), nse_share("BBB", close=106.0), nse_share("CCC")],
        STAMP,
        ranges={"AAA": (110, 106), "BBB": (106, 100), "CCC": (104, 100)},
    )
    broker.rows["AAA"] = day_rows(LAST, [106, 106, 106, 107, 109.5, *[110] * 70], volume=500)
    broker.rows["BBB"] = day_rows(LAST, [100] * 8 + [106] * 67, volume=200)
    test = run(ask(days=1, symbols=[]))
    assert test["problem"] is None
    # CCC never moved 5%, so it is not even downloaded.
    assert {symbol for symbol, *_rest in broker.asked} == {"AAA", "BBB"}
    assert test["result"]["listed"] == [2]

    config = filters.default_config()
    counts = stock_filter_db.loaded_dates()
    found = day_lists.candidates(config, [LAST], counts)[LAST]
    candles = {symbol: loaded(symbol, LAST, LAST) for symbol in ("AAA", "BBB")}
    joined = {
        symbol: join
        for symbol, stock in found.items()
        if (join := day_lists.joins_at(config, LAST, stock, candles[symbol])) is not None
    }
    watched = day_lists.in_order(joined)
    assert [(w.symbol, w.side, w.from_minute) for w in watched] == [
        ("AAA", "buy", 570),
        ("BBB", "buy", 630),
    ]


def test_a_quote_uses_only_candles_that_had_closed():
    candles = past_candles.clean(day_rows(LAST, [100, 101, 102, 103]), 5)
    number = (LAST - date(1970, 1, 1)).days
    assert day_lists.quote_at(candles, number, 9 * 60 + 19, 90) is None
    quote = day_lists.quote_at(candles, number, 9 * 60 + 29, 90)
    assert quote is not None
    assert (quote.price, quote.open, quote.volume, quote.previous_close) == (101, 100, 200, 90)


def test_nifty_direction_is_against_the_day_before():
    before = prev_trading_day(LAST)
    candles = past_candles.clean(day_rows(before, [100, 200]) + day_rows(LAST, [199, 201]), 5)
    assert list(past_test.nifty_up(candles).values()) == [False, True]


# --- Prices checked against NSE -------------------------------------------------


def nse_says(day, **changes):
    """NSE's file for a day of UP_DAY in AAA, with what the test changes."""
    share = {"close": 103.5, "volume": 7500, **changes}
    high_low = (share.pop("high", 103.5), share.pop("low", 100))
    stock_filter_db.save_day(day, [nse_share("AAA", **share)], STAMP, ranges={"AAA": high_low})


def test_prices_that_agree_with_nse_are_counted_as_checked(broker):
    broker.rows["AAA"] = day_rows(LAST, UP_DAY)
    nse_says(LAST, volume=5000)
    checks = run(ask(days=1))["result"]["checks"]
    assert (checks["checked"], checks["unchecked"], checks["left_out"]) == (1, 0, [])
    # The volume is far off, which matters only to a setup that decides by it.
    assert checks["volume_off"] == 1


@pytest.mark.parametrize(
    ("purpose", "rescaled"), [("BONUS 2:1", 1), (None, 0)], ids=["split", "wrong prices"]
)
def test_a_day_from_before_a_split_is_compared_on_the_brokers_scale(broker, purpose, rescaled):
    """The broker shows a third of what was paid that day, as after a bonus of two for one."""
    broker.rows["AAA"] = day_rows(LAST, UP_DAY)
    nse_says(LAST, high=310.5, low=300, close=310.5, volume=2500)
    if purpose is not None:
        stock_filter_db.db_session.add(
            stock_filter_db.NsePriceChange(
                symbol="AAA", ex_date=LAST + timedelta(days=1), purpose=purpose
            )
        )
        stock_filter_db.db_session.commit()
    monday = NOW + timedelta(days=4)
    checks = past_test.Checks()
    truth, scale = past_test.Truth(monday.date()).of("AAA", LAST, loaded("AAA", LAST, LAST))
    assert truth is not None
    assert checks.passes(("AAA", LAST), loaded("AAA", LAST, LAST), truth, 75, True) is bool(
        rescaled
    )
    assert (scale != 1) is bool(rescaled)


def test_a_day_nse_has_no_file_for_is_counted_as_not_checked(broker):
    broker.rows["AAA"] = day_rows(LAST, UP_DAY)
    checks = run(ask(days=1))["result"]["checks"]
    assert (checks["checked"], checks["unchecked"]) == (0, 1)


def test_no_result_when_prices_differ_from_nse(broker):
    broker.rows["AAA"] = day_rows(LAST, UP_DAY)
    nse_says(LAST, high=110)
    test = run(ask(days=1))
    assert (test["status"], test["result"]) == ("failed", None)
    assert "1 of 1 stock days, first AAA on 2026-12-24" in test["problem"]


def test_one_wrong_stock_day_is_left_out_and_named():
    checks = past_test.Checks()
    candles = past_candles.clean(day_rows(LAST, [100, 101]), 5)
    truth = NseDay(high=101, low=100, close=101, volume=200, traded_value=1)
    for number in range(20):
        nse = dataclasses.replace(truth, low=90) if number == 7 else truth
        assert checks.passes((f"S{number}", LAST), candles, nse, 75, False) is (number != 7)
    checks.judge(past_test.MOST_LEFT_OUT)
    assert checks.to_dict()["left_out"] == [
        {"symbol": "S7", "date": "2026-12-24", "what": "low", "broker": 100, "nse": 90}
    ]


@pytest.mark.parametrize(("kind", "days_left"), [("stock", 1), ("swing", 0)])
def test_a_wrong_day_drops_a_stock_from_a_whole_swing_test(broker, kind, days_left):
    before = prev_trading_day(LAST)
    names = ["AAA", *(f"S{number}" for number in range(9))]
    for day, high in ((before, 100), (LAST, 110)):
        shares = [nse_share(name, close=100, volume=7500) for name in names]
        ranges = {name: (high if name == "AAA" else 100, 100) for name in names}
        stock_filter_db.save_day(day, shares, STAMP, ranges=ranges)
    minutes = past_candles.WHOLE_DAY if kind == "swing" else 5
    prices = [100] if kind == "swing" else [100] * 75
    rows = day_rows(before, prices, 7500 // len(prices)) + day_rows(LAST, prices)
    candles = dict.fromkeys(names, past_candles.clean(rows, minutes))
    setup = simple_setup(kind)
    request = wanted.TestRequest({"A": setup}, 2, (), 0, kind)
    job = past_test.Job(begin(request), "me", request)
    listed = [simulate.Watched(name, "both", 0) for name in names]
    good = job._checked(candles, {before: listed, LAST: listed}, past_test.Checks(), False)
    kept = [[stock.symbol for stock in watched].count("AAA") for watched in good.values()]
    assert kept == [days_left, 0]
    assert [len(watched) for watched in good.values()] == [9 + days_left, 9]


@pytest.mark.parametrize(
    ("change", "by_volume", "what"),
    [
        ({}, True, None),
        ({"high": 100.51}, False, "high"),
        ({"high": 100.49}, False, None),
        ({"close": 102}, False, "close"),
        ({"close": 101}, False, None),
        ({"volume": 50_000}, True, "volume"),
        ({"volume": 50_000}, False, None),
    ],
)
def test_each_figure_is_held_to_its_allowance(change, by_volume, what):
    candles = past_candles.clean(day_rows(LAST, [100] * 375, minutes=1), 1)
    truth = NseDay(**{"high": 100, "low": 100, "close": 100, "volume": 37_500, "traded_value": 1})
    problem = check_day(candles, dataclasses.replace(truth, **change), 375, by_volume)
    assert (problem and problem.what) == what


def test_missing_minutes_count_only_when_their_volume_is_missing_too():
    candles = past_candles.clean(day_rows(LAST, [100] * 369, minutes=1), 1)
    traded = float(candles.volume.sum())
    # A busy stock that nobody traded for 6 minutes: every share NSE counted is there.
    whole = NseDay(high=100, low=100, close=100, volume=traded, traded_value=1e9)
    assert check_day(candles, whole, 375, False) is None
    short = dataclasses.replace(whole, volume=traded * 1.2)
    problem = check_day(candles, short, 375, False)
    assert problem is not None and (problem.what, problem.broker, problem.nse) == (
        "minutes",
        369,
        375,
    )
    assert check_day(candles, dataclasses.replace(short, traded_value=1e6), 375, False) is None


def test_saved_prices_with_more_than_two_decimals_keep_them():
    rows = day_rows(LAST, [100.05, 100.0525])
    candles = past_candles.clean(rows, 5)
    again = past_candles._unpack(past_candles._pack(candles), 5)
    assert again.close.tolist() == [100.05, 100.0525]


# --- The limits setups share ----------------------------------------------------


def ask_two(symbols):
    raw = {"days": 1, "symbols": symbols, "worse_pct": 0}
    setup = breakout_setup()
    setup["entry"]["first"] = "list"
    parsed = parse_setup(setup)
    return wanted.parse_request(raw, {"A": parsed, "B": parsed})


def share(monkeypatch, **changes):
    config = {**desk_settings.START, **changes}
    monkeypatch.setattr(desk_settings, "load", lambda _user: config)


def test_one_setup_keeps_to_the_sections_open_trades(broker, monkeypatch):
    share(monkeypatch, stock_open=1)
    broker.rows = {"AAA": day_rows(LAST, UP_DAY), "BBB": day_rows(LAST, UP_DAY)}
    result = run(ask(days=1, symbols=["AAA", "BBB"]))["result"]
    (setup,) = result["setups"]
    assert [trade["symbol"] for trade in setup["trades"]] == ["AAA"]
    assert setup["missed"] == [{"reason": "section_open", "count": 1}]
    assert result["together"] is None


def test_several_setups_are_also_tested_together(broker, monkeypatch):
    share(monkeypatch, stock_open=1)
    broker.rows["AAA"] = day_rows(LAST, UP_DAY)
    result = run(ask_two(["AAA"]))["result"]
    # Alone each has the one trade to itself; together they share it.
    assert [setup["all"]["trades"] for setup in result["setups"]] == [1, 1]
    (trade,) = result["together"]["trades"]
    assert trade["setup"] == "A"
    assert result["together"]["missed"] == [{"reason": "section_open", "count": 1}]


def test_filters_that_cannot_know_the_past_are_said(broker, monkeypatch):
    raw = filters.default_config().to_dict()
    for name in ("pe", "fno_only"):
        raw["filters"][name]["on"] = True
    config = filters.parse_config(raw)
    monkeypatch.setattr(scan, "settings_for", lambda _user: (config, False))
    request = ask(days=1, symbols=[])
    job = past_test.Job(begin(request), "me", request)
    # NSE's file is not there to list stocks from; what the filters cannot know is noted first.
    with pytest.raises(nse_daily.NotPublished):
        job._filtered([LAST])
    assert job.cautions == ["pe", "fno"]


# --- Replays --------------------------------------------------------------------


def test_a_replay_tells_the_day_in_order(broker, monkeypatch):
    share(monkeypatch, stock_open=1)
    broker.rows = {"AAA": day_rows(LAST, UP_DAY), "BBB": day_rows(LAST, UP_DAY)}
    result = run(ask(days=1, symbols=["AAA", "BBB"], replay=True))["result"]
    assert result["account"] == {"money": 100_000, "most_open": 1, "loss": 1500}
    (told,) = result["setups"][0]["replay"]
    assert told["date"] == LAST.isoformat()
    opens = int(datetime(2026, 12, 24, 9, 15, tzinfo=IST).timestamp())
    assert [
        (event["kind"], event.get("symbol"), (event["time"] - opens) // 60)
        for event in told["events"]
    ] == [
        ("watching", None, 0),
        ("opened", "AAA", 20),
        ("skipped", "BBB", 20),
        ("closed", "AAA", 30),
    ]
    watching, opened, skipped, closed = told["events"]
    assert watching["symbols"] == ["AAA", "BBB"]
    assert opened["why"] == skipped["why"] != ""
    assert skipped["reason"] == "section_open"
    assert (closed["reason"], closed["net"]) == ("target", result["setups"][0]["all"]["net"])


def test_a_replay_of_two_setups_names_each_and_when_the_day_ended(broker, monkeypatch):
    share(monkeypatch, total_loss=500, stock_money=1_000_000)
    fall = [100, 100, 100, 101, 101, *[90] * 70]
    broker.rows["AAA"] = day_rows(LAST, fall)
    request = dataclasses.replace(ask_two(["AAA"]), replay=True)
    (told,) = run(request)["result"]["together"]["replay"]
    assert {event["setup"] for event in told["events"] if event["kind"] == "opened"} == {"A", "B"}
    ended = [event for event in told["events"] if event["kind"] == "ended"]
    # A lost its own limit in the same minute; B is stopped by what they lost together.
    assert [(event["setup"], event["reason"]) for event in ended] == [("A", "loss"), ("B", "total")]
    opens = datetime(2026, 12, 24, 9, 15, tzinfo=IST).timestamp()
    assert all(20 <= (event["time"] - opens) / 60 <= 26 for event in ended)


def test_a_day_ended_by_its_last_trade_ends_at_the_square_off():
    setup = simple_setup()
    setup["entry"].update(most_run_pct=0, most_late_pct=0)
    setup["limits"]["losses_in_row"].update(on=True, count=1)
    (walk,) = minute_walk([setup], [100] * 15 + [99] * 25)
    (day,) = walk.ended
    assert walk.ended[day] == "losses_in_row"
    assert (
        walk.ended_at[day] == day * 86_400 - 19_800 + minutes_of(setup["times"]["square_off"]) * 60
    )


def test_a_long_test_keeps_no_replay(broker):
    broker.rows["AAA"] = day_rows(LAST, UP_DAY)
    assert "replay" not in run(ask(days=1))["result"]["setups"][0]


def test_a_chosen_day_is_the_last_one_tested(broker):
    before = prev_trading_day(LAST)
    broker.rows["AAA"] = day_rows(before, UP_DAY) + day_rows(LAST, [100] * 75)
    result = run(ask(days=1, last_day=before.isoformat()))["result"]
    assert (result["from"], result["to"]) == (before.isoformat(), before.isoformat())
    assert result["setups"][0]["all"]["trades"] == 1


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"last_day": "2026-12-25"}, "Choose a trading day that is over"),
        ({"last_day": "2026-12-28"}, "Choose a trading day that is over"),
        ({"last_day": "2020-01-01"}, "Choose a trading day that is over"),
        ({"last_day": 5}, "could not be read"),
        ({"last_day": "soon"}, "could not be read"),
        ({"replay": "true"}, "could not be read"),
        ({"replay": True, "days": 6}, "up to 5 days"),
    ],
)
def test_a_replay_that_cannot_be_done_is_refused(broker, changes, words):
    with pytest.raises(SetupError, match=words):
        ask(**changes)


def test_too_few_days_before_the_chosen_one_is_refused(broker):
    first = wanted.trading_days(wanted.MOST_DAYS, past_test.now_ist())[0]
    assert ask(days=1, last_day=first.isoformat()).last_day == first
    with pytest.raises(SetupError, match="not 2 trading days"):
        ask(days=2, last_day=first.isoformat())


def test_a_swing_replay_can_hold_more_days():
    body = {"symbols": [], "worse_pct": 0, "replay": True}
    asked = wanted.parse_request({**body, "days": 60}, {"A": {}}, "swing")
    assert (asked.replay, asked.days) == (True, 60)
    with pytest.raises(SetupError, match="up to 60 days"):
        wanted.parse_request({**body, "days": 61}, {"A": {}}, "swing")


def test_the_page_gets_the_saved_minutes_of_a_day(broker, client):
    broker.rows["AAA"] = day_rows(LAST, UP_DAY)
    test_id = begin(ask(days=1))
    past_test.run(test_id, "me", ask(days=1))
    path = f"/trade-setups/api/tests/{test_id}/prices"
    found = client.get(path, query_string={"symbol": "AAA", "day": LAST.isoformat()}).get_json()
    assert len(found["data"]["time"]) == 375
    assert found["data"]["close"][-1] == 103.5
    for query, code in (
        ({"symbol": "BBB", "day": LAST.isoformat()}, 404),
        ({"symbol": "AAA", "day": "2026-01-01"}, 404),
        ({"symbol": "AAA", "day": "x"}, 400),
        ({}, 400),
    ):
        assert client.get(path, query_string=query).status_code == code
    other = client.get("/trade-setups/api/tests/999/prices", query_string={"symbol": "AAA"})
    assert other.status_code == 404


class DailyToo(Broker):
    """A broker whose daily candles are a rising or falling line up to the days it has."""

    def __init__(self, step):
        super().__init__()
        self.step = step

    def get_history(self, symbol, exchange, interval, start, end, **kwargs):
        if interval != "D":
            return super().get_history(symbol, exchange, interval, start, end, **kwargs)
        self.asked.append((symbol, interval, start, end))
        days = [LAST - timedelta(days=back) for back in range(90, -1, -1)]
        rows = [
            day_rows(day, [100 + self.step * at], 1, 1)[0]
            for at, day in enumerate(days)
            if day.weekday() < 5 and start <= day.isoformat() <= end
        ]
        return True, {"data": rows}, 200


@pytest.mark.parametrize(("step", "kept"), [(0.5, True), (-0.5, False)])
def test_a_winning_trade_is_kept_only_in_a_stock_whose_days_rise(broker, monkeypatch, step, kept):
    daily = DailyToo(step)
    monkeypatch.setattr(history_service, "get_history", daily.get_history)
    before = prev_trading_day(LAST)
    daily.rows["AAA"] = day_rows(before, UP_DAY) + day_rows(LAST, [104] * 75)
    setup = breakout_setup()
    setup["exits"]["target"]["on"] = False
    setup["exits"]["keep"].update(on=True, target_pct=0)
    raw = {"days": 2, "symbols": ["AAA"], "worse_pct": 0, "replay": True}
    result = run(wanted.parse_request(raw, {"A": parse_setup(setup)}))["result"]
    trades = result["setups"][0]["trades"]
    reasons = [trade["exits"][-1]["reason"] for trade in trades]
    assert reasons == (["kept", "test_end"] if kept else ["square_off"])
    if kept:
        assert trades[1]["exits"][0]["price"] == 104
        # One request covers every day of the test.
        assert [asked[1] for asked in daily.asked].count("D") == 1


def test_a_swing_replay_shows_the_days_before_it_too(broker, client):
    rows = [day_rows(LAST - timedelta(days=back), [100 + back], 1, 1)[0] for back in range(30)]
    broker.rows["AAA"] = rows[::-1]
    raw = {"days": 5, "symbols": ["AAA"], "worse_pct": 0, "replay": True}
    setup = starting_setup("average_cross", "swing")
    setup["entry"].update(stocks="chosen", symbols="AAA")
    request = wanted.parse_request(raw, {"A": parse_setup(setup, "swing")}, "swing")
    test = run(request)
    assert [len(test["result"]["setups"][0]["replay"])] == [5]
    path = f"/trade-setups/api/tests/{test['id']}/prices"
    found = client.get(path, query_string={"symbol": "AAA", "day": LAST.isoformat()}).get_json()
    assert len(found["data"]["time"]) == 30
    assert found["data"]["close"][-1] == 100


# --- Every entry rule ----------------------------------------------------------


def rising_days(count, symbol_days=UP_DAY):
    days = wanted.trading_days(count, NOW)
    return [row for day in days for row in day_rows(day, symbol_days)]


def test_every_entry_rule_is_tried_on_the_same_days(broker):
    broker.rows["AAA"] = rising_days(30)
    result = run(ask(days=30, compare=True))["result"]
    rows = result["compared"]["rules"]
    assert len(rows) + len(result["compared"]["untried"]) == 14
    assert (result["days"], result["stocks"], result["setups"]) == (30, 1, [])
    (own,) = [row for row in rows if row["own"]]
    assert (own["rule"], own["all"]["trades"]) == ("opening_range", 30)
    # The same setup in a test of its own makes the same.
    alone = run(ask(days=30))["result"]["setups"][0]["all"]
    assert own["all"] == alone
    # The prices were downloaded once, not once a rule.
    assert len({tuple(asked) for asked in broker.asked}) == len(broker.asked)


def test_wrong_volumes_stop_only_the_rules_that_use_them(broker):
    broker.rows["AAA"] = rising_days(30)
    for day in wanted.trading_days(30, NOW):
        nse_says(day, volume=1_000_000)
    result = run(ask(days=30, compare=True))["result"]
    (untried,) = result["compared"]["untried"]
    assert untried["name"] == "VWAP"
    assert "differ from NSE" in untried["problem"]
    assert len(result["compared"]["rules"]) == 13
    assert result["checks"]["left_out_count"] == 0


@pytest.mark.parametrize(
    "changes",
    [{"days": 29, "compare": True}, {"days": 30, "compare": 1}, {"compare": True, "replay": True}],
)
def test_a_comparison_that_cannot_be_done_is_refused(broker, changes):
    with pytest.raises(SetupError):
        ask(**changes)


def test_a_comparison_takes_one_setup(broker):
    setups = {"A": parse_setup(breakout_setup()), "B": parse_setup(breakout_setup())}
    raw = {"days": 60, "symbols": [], "worse_pct": 0, "compare": True}
    with pytest.raises(SetupError, match="one strategy"):
        wanted.parse_request(raw, setups)


# --- Improvements --------------------------------------------------------------

#: It breaks out, falls through a 1% stop loss, then rises to the target.
SHAKEN_DAY = [100, 100, 100, 101, 101, 99.8, 102, *[103.5] * 68]


def test_an_improvement_is_found_in_the_trades_and_tested_on_the_same_days(broker):
    broker.rows["AAA"] = rising_days(30, SHAKEN_DAY)
    setup = breakout_setup()
    setup["limits"]["per_stock"].update(on=True, count=1)
    raw = {"days": 30, "symbols": ["AAA"], "worse_pct": 0, "improve": True}
    request = wanted.parse_request(raw, {"A": parse_setup(setup)})
    assert wanted.restored(request.to_dict()) == request
    result = run(request)["result"]
    improved = result["improved"]
    (found,) = result["setups"]
    assert improved["own"]["all"] == found["all"]
    assert found["all"]["net"] < 0
    assert {trade["lesson"] for trade in found["trades"]} == {"came_back"}
    (wider,) = [row for row in improved["tried"] if row["rule"] == "wider_stop"]
    assert wider["better"] is True
    assert wider["all"]["net"] > 0
    assert wider["config"]["exits"]["stop"]["value"] == 1.5
    # The strategy itself stays as it was, and prices are asked for once.
    assert improved["own"]["config"]["exits"]["stop"]["value"] == 1
    assert len({tuple(asked) for asked in broker.asked}) == len(broker.asked)


@pytest.mark.parametrize(
    "changes",
    [
        {"days": 4, "improve": True},
        {"days": 30, "improve": 1},
        {"days": 30, "improve": True, "compare": True},
        {"days": 1, "improve": True, "replay": True},
    ],
)
def test_a_search_for_improvements_that_cannot_be_done_is_refused(broker, changes):
    with pytest.raises(SetupError):
        ask(**changes)


# --- Results -----------------------------------------------------------------


def closed(net, minute, symbol="AAA", reason="stop", day=20_000):
    at = day * 86_400 - 19_800 + minute * 60
    return {
        "symbol": symbol,
        "side": "buy",
        "entry_time": at,
        "exits": [{"time": at + 60, "reason": reason, "price": 1, "quantity": 1}],
        "gross": net + 10,
        "charges": 10,
        "net": net,
    }


def test_totals_of_a_known_run_of_trades():
    trades = [closed(net, 600 + i) for i, net in enumerate([100, -50, -30, 200, -120, 0])]
    assert results.totals(trades) == {
        "trades": 6,
        "net": 100,
        "gross": 160,
        "charges": 60,
        "wins": 2,
        "win_rate": 33.3,
        "average_win": 150,
        "average_loss": -66.67,
        "profit_factor": 1.5,
        "largest_fall": 120,
        "losing_row": 2,
    }


def test_no_trades_give_no_rates_rather_than_zero():
    found = results.totals([])
    assert found["trades"] == 0 and found["net"] == 0
    assert found["win_rate"] is found["average_win"] is found["profit_factor"] is None


def test_the_latest_days_are_shown_apart():
    days = list(range(20_000, 20_010))
    trades = [closed(10, 600, day=20_006), closed(-5, 600, day=20_007)]
    found = results.summarise(trades, days, {20_007: "loss"}, {"open": 2})
    assert found["earlier"]["net"] == 10 and found["latest"]["net"] == -5
    assert found["latest_from"] == results.date_of(20_007)
    assert found["days"][7]["ended"] == "loss" and found["days"][0]["trades"] == 0
    assert found["missed"] == [{"reason": "open", "count": 2}]


def test_trades_are_added_up_by_the_hour_they_opened_in():
    # 9:20, 10:00 and 10:59 in IST.
    trades = [closed(10, 560), closed(-5, 600), closed(20, 659)]
    saved = results.summarise(trades, [20_000], {}, {})
    expected = [(9, 1, 1, 10), (10, 2, 1, 15)]
    found = results.by_hour({"setups": [saved], "together": saved})
    for summary in (found["setups"][0], found["together"]):
        rows = [(row["hour"], row["trades"], row["wins"], row["net"]) for row in summary["hours"]]
        assert rows == expected
    assert results.by_hour({"setups": [saved]})["together"] is None


# --- Routes ------------------------------------------------------------------


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr("utils.session.is_session_valid", lambda: True)
    app = Flask(__name__)
    app.secret_key = "test"
    app.register_blueprint(trade_setups_bp)
    with app.test_client() as made:
        with made.session_transaction() as stored_session:
            stored_session["user"] = "me"
        yield made


BASE = "/trade-setups/api"


def test_the_starting_setups_are_there_the_first_time(client):
    data = client.get(f"{BASE}/setups").get_json()["data"]
    assert [setup["name"] for setup in data["setups"]] == list(starting_setups("stock"))
    assert len(client.get(f"{BASE}/setups").get_json()["data"]["setups"]) == 2
    assert len(data["settings"]["rules"]) == 17


def test_a_setup_is_added_changed_and_deleted(client):
    client.get(f"{BASE}/setups")
    config = starting_setup()
    config["quantity"]["risk"] = 750
    made = client.post(f"{BASE}/setups", json={"name": " Mine ", "config": config}).get_json()
    setup_id = made["data"]["id"]
    assert stored_setup(setup_id)["config"]["quantity"]["risk"] == 750
    assert stored_setup(setup_id)["name"] == "Mine"
    taken = client.post(f"{BASE}/setups", json={"name": "Mine", "config": config})
    assert taken.status_code == 409 and "already have" in taken.get_json()["message"]
    config["exits"]["stop"]["value"] = 0
    refused = client.put(f"{BASE}/setups/{setup_id}", json={"name": "Mine", "config": config})
    assert refused.status_code == 400 and "Stop loss" in refused.get_json()["message"]
    assert client.delete(f"{BASE}/setups/{setup_id}").status_code == 200
    assert client.delete(f"{BASE}/setups/{setup_id}").status_code == 404


def test_a_setup_is_hidden_and_shown_again(client):
    first, second = client.get(f"{BASE}/setups").get_json()["data"]["setups"]
    assert (first["hidden"], second["hidden"]) == (False, False)
    path = f"{BASE}/setups/{first['id']}"
    for wrong in ({}, {"hidden": "false"}, {"hidden": 1}):
        assert client.patch(path, json=wrong).status_code == 400
    for hidden in (True, False):
        assert client.patch(path, json={"hidden": hidden}).status_code == 200
        # Saving it again keeps it where it is.
        body = {"name": first["name"], "config": first["config"]}
        assert client.put(path, json=body).status_code == 200
        shown = client.get(f"{BASE}/setups").get_json()["data"]["setups"]
        assert [each["hidden"] for each in shown] == [hidden, False]
    assert client.patch(f"{BASE}/setups/9999", json={"hidden": True}).status_code == 404


def test_a_running_setup_is_not_hidden(client, monkeypatch):
    first, second = client.get(f"{BASE}/setups").get_json()["data"]["setups"]
    runs = [{"setup_id": first["id"], "mode": "sandbox"}]
    monkeypatch.setattr("blueprints.trade_setups.trade_desk_db.list_runs", lambda _user: runs)
    reply = client.patch(f"{BASE}/setups/{first['id']}", json={"hidden": True})
    assert (reply.status_code, "Stop it first" in reply.get_json()["message"]) == (409, True)
    other = client.patch(f"{BASE}/setups/{second['id']}", json={"hidden": True})
    assert other.status_code == 200


def test_an_older_install_can_hide_a_setup(tmp_path):
    from sqlalchemy import text

    from database.engine_factory import create_db_engine

    engine = create_db_engine(f"sqlite:///{tmp_path}/old.db")
    assert trade_setups_db.needs_hiding(engine) is False
    trade_setups_db.Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE trade_setups DROP COLUMN hidden"))
    assert trade_setups_db.ensure_hiding(engine) is True
    assert trade_setups_db.ensure_hiding(engine) is False
    engine.dispose()


def test_the_first_swing_setup_trades_the_swing_list():
    (swing,) = starting_setups("swing").values()
    assert swing["entry"]["stocks"] == "filters"
    assert parse_setup(swing, "swing") == swing


def test_another_users_setup_is_out_of_reach(client):
    other = trade_setups_db.save_setup("you", "stock", "Yours", starting_setup(), STAMP)
    assert other is not None
    client.get(f"{BASE}/setups")
    body = {"name": "Taken", "config": starting_setup()}
    assert client.put(f"{BASE}/setups/{other}", json=body).status_code == 404
    assert client.delete(f"{BASE}/setups/{other}").status_code == 404
    assert stored_setup(other, "you")["name"] == "Yours"


def test_the_last_setup_is_kept(client):
    first, second = client.get(f"{BASE}/setups").get_json()["data"]["setups"]
    assert client.delete(f"{BASE}/setups/{first['id']}").status_code == 200
    assert client.delete(f"{BASE}/setups/{second['id']}").status_code == 409


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"setup_ids": []}, "Choose 1 to 4"),
        ({"setup_ids": ["1"]}, "Choose the strategies"),
        ({"setup_ids": [True]}, "Choose the strategies"),
        ({"days": 0}, "between 1 and 60"),
        ({"days": 61}, "between 1 and 60"),
        ({"days": "20"}, "between 1 and 60"),
        ({"worse_pct": True}, "worse price"),
        ({"worse_pct": 6}, "worse price"),
        ({"symbols": "AAA"}, "could not be read"),
        ({"symbols": [f"S{i}" for i in range(51)]}, "at most 50"),
    ],
)
def test_a_wrong_test_request_is_refused(client, change, words):
    ids = [setup["id"] for setup in client.get(f"{BASE}/setups").get_json()["data"]["setups"]]
    body = {"setup_ids": ids, "days": 5, "symbols": [], "worse_pct": 0.05, **change}
    reply = client.post(f"{BASE}/tests", json=body)
    assert reply.status_code == 400 and words in reply.get_json()["message"]


def test_the_cost_of_a_setup_is_worked_out_and_nothing_is_saved(client):
    config = starting_setup()
    before = client.get(f"{BASE}/setups").get_json()["data"]["setups"]
    body = {"kind": "stock", "config": config, "price": 500}
    found = client.post(f"{BASE}/costs", json=body).get_json()["data"]
    assert (found["quantity"], found["value"]) == (40, 20_000)
    assert 0 < found["charges"] < 100
    assert client.get(f"{BASE}/setups").get_json()["data"]["setups"] == before
    for wrong in ({"price": "500"}, {"kind": "shares"}, {"config": {}}):
        assert client.post(f"{BASE}/costs", json={**body, **wrong}).status_code == 400


def test_a_test_is_started_listed_and_stopped(client, monkeypatch):
    ids = [setup["id"] for setup in client.get(f"{BASE}/setups").get_json()["data"]["setups"]]
    jobs = []

    class Scheduler:
        def add_job(self, job, args, **_kwargs):
            jobs.append((job, args))

    monkeypatch.setattr("services.strategy_module.scheduler.start", Scheduler)
    body = {"setup_ids": ids, "days": 5, "symbols": ["aaa", "AAA "], "worse_pct": 0.05}
    started = client.post(f"{BASE}/tests", json=body)
    test_id = started.get_json()["data"]["id"]
    assert started.status_code == 202 and jobs[0][0] is past_test.run
    assert jobs[0][1][2].symbols == ("AAA",)
    assert client.post(f"{BASE}/tests", json=body).status_code == 409
    assert client.delete(f"{BASE}/tests/{test_id}").status_code == 409
    (listed,) = client.get(f"{BASE}/tests").get_json()["data"]["tests"]
    assert listed["status"] == "running" and "result" not in listed
    assert client.post(f"{BASE}/tests/{test_id}/stop").status_code == 200
    assert client.post(f"{BASE}/tests/{test_id}/stop").status_code == 409
    assert client.get(f"{BASE}/tests/{test_id}").get_json()["data"]["status"] == "stopped"
    assert client.delete(f"{BASE}/tests/{test_id}").status_code == 200
    assert client.get(f"{BASE}/tests/{test_id}").status_code == 404


def test_a_day_of_a_test_is_played_with_the_tests_own_settings(broker, client, monkeypatch):
    before = prev_trading_day(LAST)
    broker.rows["AAA"] = day_rows(before, UP_DAY) + day_rows(LAST, [100] * 75)
    test = run(ask(days=2))

    def start(user, request):
        test_id = begin(request)
        past_test.run(test_id, user, request)
        return test_id

    monkeypatch.setattr(past_test, "start", start)
    url = f"{BASE}/tests/{test['id']}/play"
    first = client.post(url, json={"day": before.isoformat()})
    assert first.status_code == 202
    played = stored_test(first.get_json()["data"]["id"])
    assert played["request"]["setups"] == test["request"]["setups"]
    (told,) = played["result"]["setups"][0]["replay"]
    assert told["date"] == before.isoformat()
    days = {row["date"]: row["net"] for row in test["result"]["setups"][0]["days"]}
    assert played["result"]["setups"][0]["all"]["net"] == days[before.isoformat()] != 0
    # The same day again is not worked out twice; another day is.
    again = client.post(url, json={"day": before.isoformat()})
    assert (again.status_code, again.get_json()["data"]["id"]) == (200, played["id"])
    assert client.post(url, json={"day": LAST.isoformat()}).status_code == 202


@pytest.mark.parametrize("body", [{}, {"day": 5}, {"day": "soon"}, {"day": "2026-12-25"}])
def test_a_day_that_is_not_in_the_test_is_not_played(broker, client, body):
    broker.rows["AAA"] = day_rows(LAST, UP_DAY)
    test = run(ask(days=1))
    assert client.post(f"{BASE}/tests/{test['id']}/play", json=body).status_code == 400
    assert client.post(f"{BASE}/tests/999/play", json={"day": "2026-12-24"}).status_code == 404
    assert len(trade_setups_db.list_tests("me")) == 1


def test_only_a_finished_test_has_days_to_play(client):
    test_id = begin(ask())
    played = client.post(f"{BASE}/tests/{test_id}/play", json={"day": LAST.isoformat()})
    assert played.status_code == 400
    assert "no days to play" in played.get_json()["message"]


def test_a_swing_test_is_played_from_before_the_day_to_after_it():
    days = [day.isoformat() for day in wanted.trading_days(70, NOW)]
    config = starting_setups("swing")
    raw = {"days": 70, "symbols": [], "worse_pct": 0}
    test = wanted.parse_request(raw, {"A": next(iter(config.values()))}, "swing", NOW).to_dict()
    # The days asked for, and the last of them: day 2 from the start, day 25 from 20 before it.
    for at, length, last in ((2, 60, 59), (25, 60, 64), (69, 21, 69)):
        played = wanted.replay_of(test, days, days[at])
        assert (played.days, str(played.last_day)) == (length, days[last])
    del test["kind"]
    with pytest.raises(SetupError, match="older version"):
        wanted.replay_of(test, days, days[2])


def test_playing_days_never_pushes_a_test_out(monkeypatch):
    monkeypatch.setattr(trade_setups_db, "KEEP_TESTS", 2)
    monkeypatch.setattr(trade_setups_db, "KEEP_REPLAYS", 1)
    made = []
    for replay in (False, False, False, True, True):
        test_id = trade_setups_db.begin_test("me", {"replay": replay}, STAMP)
        trade_setups_db.finish_test(test_id, "done", STAMP, {})
        made.append(test_id)
    trade_setups_db.drop_old_tests("me")
    assert [test["id"] for test in trade_setups_db.list_tests("me")] == [made[4], made[2], made[1]]


def test_a_test_saved_without_the_hours_still_shows_them(client):
    test_id = trade_setups_db.begin_test("me", {"days": 1}, STAMP)
    summary = results.summarise([closed(10, 560), closed(-5, 600)], [20_000], {}, {})
    assert "hours" not in summary
    trade_setups_db.finish_test(test_id, "done", STAMP, {"setups": [{"name": "First", **summary}]})
    shown = client.get(f"{BASE}/tests/{test_id}").get_json()["data"]["result"]["setups"][0]
    assert [(row["hour"], row["net"]) for row in shown["hours"]] == [(9, 10), (10, -5)]


def test_a_setting_added_in_an_update_takes_its_starting_value():
    old = copy.deepcopy(starting_setup())
    del old["exits"]["time_limit"], old["limits"]["lock"]["step"], old["times"]["pause"]
    old["limits"]["stops"]["count"] = 2
    whole = parse_setup(complete(old))
    assert whole["limits"]["stops"]["count"] == 2
    assert whole["exits"]["time_limit"] == starting_setup()["exits"]["time_limit"]
    with pytest.raises(SetupError):
        parse_setup(complete({"entry": {}}))


def test_candles_come_back_as_they_were_saved():
    candles = past_candles.clean(day_rows(LAST, [100.05, 101.1]), 5)
    again = past_candles._unpack(past_candles._pack(candles), 5)
    assert again.time.dtype == np.int64
    assert again.close.tolist() == [100.05, 101.1] and again.time.tolist() == candles.time.tolist()


def test_the_usual_volume_leaves_out_the_day_itself_and_later_minutes():
    rows, day = [], prev_trading_day(LAST)
    for _ in range(20):
        rows += day_rows(day, [100] * 4, volume=100)
        day = prev_trading_day(day)
    candles = past_candles.clean(rows + day_rows(LAST, [100] * 4, volume=9_999), 5)
    number = (LAST - date(1970, 1, 1)).days
    assert day_lists.usual_volume(candles, number, 9 * 60 + 25) == 200
    # Nineteen days before it are too few for an average.
    second = (prev_trading_day(LAST) - date(1970, 1, 1)).days
    assert day_lists.usual_volume(candles, second, 9 * 60 + 25) is None


def test_the_usual_volume_by_a_time_counts_only_at_the_first_scan():
    """As in the live scan: later checks compare with the full day's average."""
    rows, day = [], prev_trading_day(LAST)
    for _ in range(20):
        rows += day_rows(day, [100] * 75, volume=10)
        day = prev_trading_day(day)
    late = past_candles.clean(rows + day_rows(LAST, [100] * 6 + [106] * 69, volume=20), 5)
    early = past_candles.clean(rows + day_rows(LAST, [106] * 75, volume=20), 5)
    daily = filters.DailyFigures(
        "AAA", "AAA", 2000.0 * filters.CRORE, 1e9, 1e12, 100, 200, 10, False
    )
    stocks = {"AAA": day_lists.Candidate(daily, 100)}
    config = filters.default_config()
    assert day_lists.joins_at(config, LAST, stocks["AAA"], late) is None
    joined = day_lists.joins_at(config, LAST, stocks["AAA"], early)
    assert joined is not None and joined.minute == minutes_of(config.scan_time)


def test_stopping_a_test_ends_its_downloads(broker, monkeypatch):
    for symbol in ("AAA", "BBB"):
        broker.rows[symbol] = day_rows(LAST, UP_DAY)
    request = ask(symbols=["AAA", "BBB"], days=1)
    test_id = begin(request)
    answer = broker.get_history

    def stop_during_the_first(*args, **kwargs):
        trade_setups_db.stop_test("me", test_id, STAMP)
        return answer(*args, **kwargs)

    monkeypatch.setattr(history_service, "get_history", stop_during_the_first)
    past_test.run(test_id, "me", request)
    assert [symbol for symbol, *_rest in broker.asked] == ["AAA"]


# --- Limit orders, late prices, swing ------------------------------------------


def walk_of(setup, prices, kind="stock", minutes=5):
    """A setup walked over candles that each open and close at one price."""
    day = LAST
    if kind == "stock":
        rows = day_rows(day, prices)
    else:
        days = [day - timedelta(days=back) for back in range(len(prices))][::-1]
        rows = [day_rows(each, [price])[0] for each, price in zip(days, prices, strict=True)]
    candles = past_candles.clean(rows, minutes)
    prepared = simulate.prepare(setup, candles)
    blank = np.zeros(len(candles), dtype=bool)
    return simulate, prepared, blank


def run_walk(setup, prices, signal_at, kind="stock", minutes=5, against_at=None):
    import dataclasses

    simulate, prepared, blank = walk_of(setup, prices, kind, minutes)
    buy = blank.copy()
    buy[signal_at] = True
    against = blank.copy()
    if against_at is not None:
        against[against_at] = True
    prepared = dataclasses.replace(
        prepared,
        buy=buy,
        sell=blank,
        against_buy=against,
        last_close=np.full(len(blank), prices[0]),
    )
    walk = simulate.Walk(setup, {"AAA": prepared}, lambda _action, _value: 0.0, 0)
    for number in sorted(set(prepared.candles.day.tolist())):
        walk.day(int(number), [simulate.Watched("AAA", "both", 0)])
    return walk


def simple_setup(kind="stock"):
    setup = starting_setup("average_cross", kind)
    if kind == "stock":
        setup["entry"]["near_limit_pct"] = 0
    setup["exits"]["stop"].update(type="percent", value=5)
    setup["exits"]["target"].update(on=False)
    setup["exits"]["trail"]["on"] = False
    setup["exits"]["opposite"]["on"] = False
    setup["quantity"].update(method="fixed", shares=1)
    return setup


def test_a_limit_order_fills_only_when_its_price_is_met():
    setup = simple_setup()
    setup["entry"].update(order="limit", limit_pct=0.1, cancel_minutes=10, most_run_pct=0)
    filled = run_walk(setup, [100, 100, 100, 101, 100.05, 100, 100], 2)
    assert [trade["entry_price"] for trade in filled.trades] == [100.05]
    missed = run_walk(setup, [100, 100, 100, 101, 101, 101, 101], 2)
    assert missed.trades == []
    assert missed.missed["not_filled"] == 1


def test_a_market_order_skips_a_price_that_ran_away():
    setup = simple_setup()
    setup["entry"].update(most_late_pct=1, most_run_pct=0)
    assert run_walk(setup, [100, 100, 100, 101.1, 101], 2).missed["ran_away"] == 1
    assert len(run_walk(setup, [100, 100, 100, 100.9, 101], 2).trades) == 1


def test_a_swing_test_carries_a_trade_over_days_until_its_stop():
    setup = simple_setup("swing")
    setup["entry"].update(most_run_pct=0)
    walk = run_walk(setup, [100, 100, 101, 102, 94, 94], 1, "swing", past_candles.WHOLE_DAY)
    (trade,) = walk.trades
    assert trade["entry_price"] == 101
    assert [each["reason"] for each in trade["exits"]] == ["stop"]
    entry_day = datetime.fromtimestamp(trade["entry_time"], IST).date()
    exit_day = datetime.fromtimestamp(trade["exits"][0]["time"], IST).date()
    assert (exit_day - entry_day).days == 2


def test_a_swing_trade_leaves_on_an_opposite_signal_at_the_next_days_open():
    """The day's candle is known only after the market has closed, so its close cannot be had."""
    setup = simple_setup("swing")
    setup["entry"].update(most_run_pct=0)
    setup["exits"]["opposite"]["on"] = True
    prices = [100, 100, 101, 104, 102, 103]
    walk = run_walk(setup, prices, 1, "swing", past_candles.WHOLE_DAY, against_at=3)
    ((exit_,),) = [trade["exits"] for trade in walk.trades]
    assert (exit_["reason"], exit_["price"]) == ("opposite", 102)


def test_an_intraday_trade_leaves_on_an_opposite_signal_as_its_candle_closes():
    setup = simple_setup()
    setup["entry"].update(most_run_pct=0, most_late_pct=0)
    setup["exits"]["opposite"]["on"] = True
    walk = run_walk(setup, [100, 100, 100, 101, 104, 102, 103], 2, against_at=4)
    ((exit_,),) = [trade["exits"] for trade in walk.trades]
    assert (exit_["reason"], exit_["price"]) == ("opposite", 104)


def test_a_swing_trade_still_open_is_valued_at_the_end():
    setup = simple_setup("swing")
    setup["entry"].update(most_run_pct=0)
    walk = run_walk(setup, [100, 100, 101, 102], 1, "swing", past_candles.WHOLE_DAY)
    assert walk.trades == []
    walk.finish((LAST - date(1970, 1, 1)).days)
    assert walk.trades[0]["exits"][0]["reason"] == "test_end"
    assert walk.trades[0]["gross"] == 1


def test_the_weeks_loss_stops_the_rest_of_the_week_in_a_test():
    from services.risk.day_limits import DayEnd, DayLimits, DayState, judge_money

    limits = DayLimits(week_loss=100)
    assert judge_money(DayState(realized=-40, week_before=-60), limits, 0).ended is DayEnd.WEEK
    assert judge_money(DayState(realized=-40, week_before=-59), limits, 0).ended is None


def minute_walk(setups, prices, shared=None, signal_at=9):
    """Setups walked over one day of 1-minute candles in AAA and BBB, all buying at once."""
    candles = past_candles.clean(day_rows(LAST, prices, minutes=1), 1)
    number = int(candles.day[0])
    walks = []
    for setup in setups:
        setup["times"]["first_entry"] = "09:15"
        made = simulate.for_days(setup, candles, {number})
        buy = np.zeros(len(candles), dtype=bool)
        buy[signal_at] = True
        made = dataclasses.replace(
            made,
            buy=buy,
            sell=buy & False,
            against_buy=buy & False,
            last_close=np.full(len(buy), prices[0]),
        )
        stocks = {"AAA": made, "BBB": made}
        walk = simulate.Walk(setup, stocks, lambda _action, _value: 0.0, 0, shared=shared)
        walks.append((walk, [simulate.Watched(symbol, "both", 0) for symbol in stocks]))
    simulate.together(walks, number)
    return [walk for walk, _watched in walks]


def test_the_order_of_prices_within_five_minutes_is_known():
    """In one 5-minute candle this day would look as if the stop loss came first."""
    setup = simple_setup()
    setup["entry"].update(most_run_pct=0, most_late_pct=0)
    setup["exits"]["target"].update(on=True, type="percent", value=2)
    (walk,) = minute_walk([setup], [100] * 11 + [102.5, 101, 90, *[90] * 20])
    assert {trade["exits"][0]["reason"] for trade in walk.trades} == {"target"}


def test_setups_together_open_no_more_than_the_section_allows():
    from services.trade_setups.simulate import Shared

    setup = simple_setup()
    setup["entry"].update(most_run_pct=0, most_late_pct=0)
    shared = Shared(money=1_000_000, most_open=3, loss=None)
    walks = minute_walk([setup, copy.deepcopy(setup)], [100] * 40, shared)
    assert [len(walk.trades) for walk in walks] == [2, 1]
    assert walks[1].missed == {"section_open": 1}
    (skipped,) = walks[1].skipped
    assert (skipped["symbol"], skipped["side"], skipped["reason"]) == ("BBB", "buy", "section_open")


def test_setups_together_spend_no_more_than_the_section_has():
    from services.trade_setups.simulate import Shared

    setup = simple_setup()
    setup["entry"].update(most_run_pct=0, most_late_pct=0)
    setup["quantity"]["shares"] = 10
    shared = Shared(money=2500, most_open=50, loss=None)
    walks = minute_walk([setup, copy.deepcopy(setup)], [100] * 40, shared)
    assert [[trade["quantity"] for trade in walk.trades] for walk in walks] == [[10, 10], [5]]


def test_the_shared_loss_limit_ends_the_day_for_every_setup():
    from services.trade_setups.simulate import Shared

    setup = simple_setup()
    setup["entry"].update(most_run_pct=0, most_late_pct=0)
    shared = Shared(money=1_000_000, most_open=50, loss=6, close=True)
    walks = minute_walk([setup, copy.deepcopy(setup)], [100] * 15 + [98] * 25, shared)
    assert [list(walk.ended.values()) for walk in walks] == [["total"], ["total"]]
    assert {trade["exits"][0]["reason"] for walk in walks for trade in walk.trades} == {"day_limit"}


def test_only_the_first_stocks_on_the_list_are_watched():
    setup = simple_setup()
    setup["entry"].update(most_run_pct=0, most_late_pct=0, most_stocks=1)
    (walk,) = minute_walk([setup], [100] * 40)
    assert [trade["symbol"] for trade in walk.trades] == ["AAA"]


def test_a_swing_trade_is_judged_on_smaller_candles_while_it_is_open():
    """The daily candle alone would take the stop loss first; the 5-minute ones show the target."""
    setup = simple_setup("swing")
    setup["entry"].update(most_run_pct=0)
    setup["exits"]["target"].update(on=True, type="percent", value=4)
    simulated, prepared, blank = walk_of(setup, [100, 100, 100], "swing", past_candles.WHOLE_DAY)
    wide = dataclasses.replace(prepared.candles, high=np.full(3, 105.0), low=np.full(3, 90.0))
    buy = blank.copy()
    buy[0] = True
    prepared = dataclasses.replace(
        prepared, candles=wide, buy=buy, sell=blank, last_close=np.full(3, 100.0)
    )
    finer = past_candles.clean(day_rows(LAST - timedelta(days=1), [100, 105, 90]), 5)
    asked = []

    def inside(symbol, day):
        asked.append((symbol, day))
        return finer

    walk = simulated.Walk(setup, {"AAA": prepared}, lambda _a, _v: 0.0, 0, inside=inside)
    for number in wide.day.tolist():
        walk.day(number, [simulate.Watched("AAA", "both", 0)])
    assert [trade["exits"][0]["reason"] for trade in walk.trades] == ["target"]
    assert asked == [("AAA", int(wide.day[1]))]
    assert walk.rough == 0


def test_small_candles_that_disagree_with_the_daily_one_are_not_used():
    """A broker that adjusts only one of them for a split would show a profit that never was."""
    setup = simple_setup("swing")
    setup["entry"].update(most_run_pct=0)
    setup["exits"]["target"].update(on=True, type="percent", value=4)
    simulated, prepared, blank = walk_of(setup, [100, 100, 100], "swing", past_candles.WHOLE_DAY)
    buy = blank.copy()
    buy[0] = True
    prepared = dataclasses.replace(prepared, buy=buy, sell=blank, last_close=np.full(3, 100.0))
    doubled = past_candles.clean(day_rows(LAST, [200, 210, 200]), 5)
    walk = simulated.Walk(
        setup, {"AAA": prepared}, lambda _a, _v: 0.0, 0, inside=lambda _symbol, _day: doubled
    )
    for number in prepared.candles.day.tolist():
        walk.day(number, [simulate.Watched("AAA", "both", 0)])
    assert walk.trades == []
    assert walk.rough == 2


def test_options_are_tested_apart_from_stocks(client, monkeypatch):
    started = []
    monkeypatch.setattr(past_test, "start", lambda _user, request: started.append(request) or 7)
    setup_id = trade_setups_db.save_setup(
        "me", "option", "Mine", starting_setup("average_cross", "option"), STAMP
    )
    stock_id = client.get(f"{BASE}/setups").json["data"]["setups"][0]["id"]
    asked = {"days": 2, "symbols": [], "worse_pct": 0}
    reply = client.post(f"{BASE}/tests", json={**asked, "setup_ids": [setup_id, stock_id]})
    assert (reply.status_code, started) == (400, [])
    assert "option strategies separately" in reply.json["message"]
    assert client.post(f"{BASE}/tests", json={**asked, "setup_ids": [setup_id]}).status_code == 202
    assert [request.kind for request in started] == ["option"]


def test_each_kind_has_its_own_setups(client):
    for kind, count in (("stock", 2), ("swing", 1), ("option", 2)):
        data = client.get(f"/trade-setups/api/setups?kind={kind}").json["data"]
        assert len(data["setups"]) == count
        for setup in data["setups"]:
            assert parse_setup(setup["config"], kind) == setup["config"]
        assert (data["settings"]["option"] is None) == (kind != "option")
    assert client.get("/trade-setups/api/setups?kind=other").status_code == 400
