"""Past tests from start to stored result, with a broker and NSE figures the test sets."""

import copy
from datetime import date, datetime, timedelta

import numpy as np
import pytest
from flask import Flask

from blueprints.trade_setups import trade_setups_bp
from database import stock_filter_db, trade_desk_db, trade_setups_db
from services import history_service
from services.stock_filter import filters, scan
from services.stock_filter.clock import IST
from services.trade_setups import past_candles, past_test, results
from services.trade_setups.settings import (
    SetupError,
    complete,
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
        rows = [
            row
            for row in self.rows[symbol]
            if start <= datetime.fromtimestamp(row["timestamp"], IST).date().isoformat() <= end
        ]
        return True, {"data": rows}, 200


@pytest.fixture
def broker(monkeypatch):
    fake = Broker()
    monkeypatch.setattr(history_service, "get_history", fake.get_history)
    monkeypatch.setattr(past_test, "now_ist", lambda: NOW)
    monkeypatch.setattr(past_candles, "now_ist", lambda: NOW)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(
        scan, "listed_symbols", lambda _exchange, _column: frozenset({"AAA", "BBB"})
    )
    return fake


def breakout_setup():
    setup = starting_setup()
    setup["entry"]["confirmations"] = []
    setup["exits"]["trail"]["on"] = False
    return setup


def ask(**changes):
    raw = {"days": 2, "symbols": ["AAA"], "worse_pct": 0, **changes}
    return past_test.parse_request(raw, {"A": parse_setup(breakout_setup())})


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


def test_a_logged_out_broker_is_named_as_the_reason(broker):
    broker.logged_in = False
    test = run(ask())
    assert test["status"] == "failed" and "Log in" in test["problem"]


def test_a_test_missing_many_stocks_is_refused_not_shown_as_a_result(broker):
    broker.rows["AAA"] = day_rows(LAST, UP_DAY)
    test = run(ask(symbols=["AAA", "BBB"]))
    assert test["status"] == "failed" and "1 of 2 stocks" in test["problem"]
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


def test_only_one_test_runs_at_a_time():
    first = begin()
    assert trade_setups_db.begin_test("me", {}, STAMP) is None
    trade_setups_db.end_interrupted_tests(STAMP)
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
        "traded_value": 1e5,
        "high_52w": 200.0,
        "low_52w": 10.0,
        "market_cap": 2000.0 * filters.CRORE,
        **changes,
    }


def test_the_filters_pick_the_stocks_a_scan_would_have(broker):
    """AAA passes at 9:30, BBB at 10:00 only, and neither because of a later price."""
    day = LAST
    for _ in range(32):
        stock_filter_db.save_day(
            day,
            [nse_share("AAA"), nse_share("BBB"), nse_share("CCC")],
            STAMP,
            ranges={"AAA": (107, 100), "BBB": (106, 100), "CCC": (104, 100)},
        )
        day = prev_trading_day(day)
    broker.rows["AAA"] = day_rows(LAST, [106, 106, 106, 107, 109.5, *[110] * 70], volume=500)
    broker.rows["BBB"] = day_rows(LAST, [100] * 8 + [106] * 67, volume=200)
    test = run(ask(days=1, symbols=[]))
    assert test["problem"] is None
    # CCC never moved 5%, so it is not even downloaded.
    assert {symbol for symbol, *_rest in broker.asked} == {"AAA", "BBB"}
    assert test["result"]["listed"] == [2]

    config = filters.default_config()
    counts = stock_filter_db.loaded_dates()
    found = past_test.candidates(config, [LAST], counts)[LAST]
    candles = {symbol: loaded(symbol, LAST, LAST) for symbol in ("AAA", "BBB")}
    watched = past_test.watch_list(config, LAST, found, candles)
    assert [(w.symbol, w.side, w.from_minute) for w in watched] == [
        ("AAA", "buy", 570),
        ("BBB", "buy", 600),
    ]


def test_a_quote_uses_only_candles_that_had_closed():
    candles = past_candles.clean(day_rows(LAST, [100, 101, 102, 103]), 5)
    number = (LAST - date(1970, 1, 1)).days
    assert past_test._quote_at(candles, number, 9 * 60 + 19, 90) is None
    quote = past_test._quote_at(candles, number, 9 * 60 + 29, 90)
    assert quote is not None
    assert (quote.price, quote.open, quote.volume, quote.previous_close) == (101, 100, 200, 90)


def test_nifty_direction_is_against_the_day_before():
    before = prev_trading_day(LAST)
    candles = past_candles.clean(day_rows(before, [100, 200]) + day_rows(LAST, [199, 201]), 5)
    assert list(past_test.nifty_up(candles).values()) == [False, True]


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
    assert len(data["settings"]["rules"]) == 15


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
        ({"setup_ids": ["1"]}, "Choose the setups"),
        ({"setup_ids": [True]}, "Choose the setups"),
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
    assert past_test._usual_volume(candles, number, 9 * 60 + 25) == 200
    # Nineteen days before it are too few for an average.
    second = (prev_trading_day(LAST) - date(1970, 1, 1)).days
    assert past_test._usual_volume(candles, second, 9 * 60 + 25) is None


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
    stocks = {"AAA": past_test._Candidate(daily, 100)}
    config = filters.default_config()
    assert past_test.watch_list(config, LAST, stocks, {"AAA": late}) == []
    assert len(past_test.watch_list(config, LAST, stocks, {"AAA": early})) == 1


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
    from services.trade_setups import simulate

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


def test_options_are_not_tested_on_past_days(client, broker):
    setup_id = trade_setups_db.save_setup(
        "me", "option", "Mine", starting_setup("average_cross", "option"), STAMP
    )
    reply = client.post("/trade-setups/api/tests", json={"setup_ids": [setup_id], "days": 2})
    assert reply.status_code == 400
    assert "expired options" in reply.json["message"]


def test_each_kind_has_its_own_setups(client):
    for kind, count in (("stock", 2), ("swing", 1), ("option", 2)):
        data = client.get(f"/trade-setups/api/setups?kind={kind}").json["data"]
        assert len(data["setups"]) == count
        for setup in data["setups"]:
            assert parse_setup(setup["config"], kind) == setup["config"]
        assert (data["settings"]["option"] is None) == (kind != "option")
    assert client.get("/trade-setups/api/setups?kind=other").status_code == 400
