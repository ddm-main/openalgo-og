"""Option setups on past days: the contract of that day, its own prices, whole lots, and saving them."""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pytest

from database import stock_filter_db, trade_desk_db, trade_setups_db
from services import history_service, option_symbol_service
from services.risk import Side
from services.stock_filter import scan
from services.stock_filter.clock import IST
from services.stock_filter.nse_daily import NotPublished, NseDataError
from services.trade_desk import contracts, schedule
from services.trade_setups import option_days, option_test, past_candles, past_test
from services.trade_setups import request as wanted
from services.trade_setups.data_check import check_option
from services.trade_setups.option_days import Listed
from services.trade_setups.settings import SetupError, parse_setup, starting_setup

#: A Wednesday and a Thursday; NIFTY's options expire on the Tuesdays after.
BEFORE, DAY = date(2026, 12, 23), date(2026, 12, 24)
NEAR, LATER = date(2026, 12, 29), date(2027, 1, 5)
NOW = datetime(2026, 12, 25, 12, tzinfo=IST)
STAMP = datetime(2026, 12, 25, 12)
STRIKES = range(24_000, 26_050, 50)
MINUTES = 375


def option_setup(**option: Any) -> dict[str, Any]:
    """One lot, 20% stop and 40% target on the option, when NIFTY leaves its first 15 minutes."""
    setup = starting_setup("opening_range", "option")
    setup["entry"].update(confirmations=[], most_late_pct=0)
    setup["exits"]["trail"]["on"] = False
    setup["option"].update(option)
    return parse_setup(setup, "option")


def minutes_from(change: dict[int, float], start: float) -> list[float]:
    """A price for each minute of a day, changing at the given minutes after 9:15."""
    price, found = start, []
    for minute in range(MINUTES):
        price = change.get(minute, price)
        found.append(price)
    return found


def rows_of(day: date, prices: list[float]) -> list[dict[str, float]]:
    opens = int(datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST).timestamp())
    return [
        {
            "timestamp": opens + at * 60,
            **dict.fromkeys(("open", "high", "low", "close"), price),
            "volume": 650,
        }
        for at, price in enumerate(prices)
    ]


class Market:
    """A broker and NSE's daily option file that agree, until a test makes them differ."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[date, list[float]]] = {}
        #: What NSE says of a contract when it is not what the broker says.
        self.nse: dict[tuple[str, date], dict[str, float]] = {}
        self.expired: set[str] = set()
        self.asked: list[tuple[str, str, str]] = []
        self.unpublished: set[date] = set()

    def index(self, change: dict[int, float], day: date = DAY, start: float = 25_000) -> None:
        self.rows.setdefault("NIFTY", {})[day] = minutes_from(change, start)

    def option(
        self, symbol: str, change: dict[int, float], day: date = DAY, start: float = 100
    ) -> None:
        self.rows.setdefault(symbol, {})[day] = minutes_from(change, start)

    def get_history(
        self, symbol: str, _exchange: str, _interval: str, start: str, end: str, **_more: Any
    ) -> tuple[bool, dict[str, Any], int]:
        self.asked.append((symbol, start, end))
        if symbol in self.expired or symbol not in self.rows:
            return False, {"message": "none"}, 400
        found = [
            row
            for day, prices in sorted(self.rows[symbol].items())
            if start <= day.isoformat() <= end
            for row in rows_of(day, prices)
        ]
        return True, {"data": found}, 200

    def fetch_file(self, day: date) -> bytes:
        if day in self.unpublished:
            raise NotPublished("NSE's file is not out yet.")
        lines = []
        for expiry in (NEAR, LATER):
            for strike in STRIKES:
                for kind in ("CE", "PE"):
                    symbol = contracts.symbol_of("NIFTY", expiry, strike, kind)
                    prices = self.rows.get(symbol, {}).get(day, [0])
                    lines.append(
                        {
                            "TradDt": day.isoformat(),
                            "TckrSymb": "NIFTY",
                            "XpryDt": expiry.isoformat(),
                            "StrkPric": f"{strike:.2f}",
                            "OptnTp": kind,
                            "HghPric": max(prices),
                            "LwPric": min(prices),
                            "LastPric": prices[-1],
                            "UndrlygPric": self.rows["NIFTY"][day][-1],
                            "OpnIntrst": 1500,
                            "ChngInOpnIntrst": 500,
                            "TtlTradgVol": 10,
                            "NewBrdLotQty": 65,
                            **self.nse.get((symbol, day), {}),
                        }
                    )
        return zipped(lines)


def zipped(lines: list[dict[str, Any]]) -> bytes:
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=list(lines[0]))
    writer.writeheader()
    writer.writerows(lines)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("day.csv", text.getvalue())
    return out.getvalue()


@pytest.fixture(autouse=True)
def empty_tables():
    modules = (stock_filter_db, trade_setups_db, trade_desk_db)
    for module in modules:
        module.Base.metadata.create_all(module.engine)
        for table in reversed(module.Base.metadata.sorted_tables):
            module.db_session.execute(table.delete())
        module.db_session.commit()
    yield
    for module in modules:
        module.db_session.remove()


@pytest.fixture
def market(monkeypatch: pytest.MonkeyPatch) -> Market:
    """NIFTY breaks above its first 15 minutes at 9:35, so a call is bought at 9:40."""
    fake = Market()
    fake.index({}, BEFORE)
    fake.index({20: 25_040})
    monkeypatch.setattr(history_service, "get_history", fake.get_history)
    monkeypatch.setattr(option_days, "fetch_file", fake.fetch_file)
    monkeypatch.setattr(option_days, "_PAUSE_BETWEEN_FILES", 0)
    monkeypatch.setattr(past_test, "now_ist", lambda: NOW)
    monkeypatch.setattr(past_candles, "now_ist", lambda: NOW)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    return fake


#: The strikes nearest to 25,040.
CALL, PUT = "NIFTY29DEC2625050CE", "NIFTY29DEC2625050PE"


def run(setup: dict[str, Any], days: int = 1, worse_pct: float = 0) -> dict[str, Any]:
    request = wanted.TestRequest({"A": setup}, days, (), worse_pct, "option")
    test_id = trade_setups_db.begin_test("me", request.to_dict(), STAMP)
    assert test_id is not None
    past_test.run(test_id, "me", request)
    test = trade_setups_db.get_test("me", test_id)
    assert test is not None
    return test


def trades_of(test: dict[str, Any]) -> list[dict[str, Any]]:
    assert test["problem"] is None
    return test["result"]["setups"][0]["trades"]


def missed_of(test: dict[str, Any]) -> dict[str, int]:
    return {each["reason"]: each["count"] for each in test["result"]["setups"][0]["missed"]}


def clock(moment: float) -> str:
    return datetime.fromtimestamp(moment, IST).strftime("%H:%M")


# --- What is bought, and what it makes ----------------------------------------------


def test_a_buy_signal_buys_the_call_of_that_day_and_sells_it_at_its_target(market: Market):
    market.option("NIFTY29DEC2625000CE", {})
    market.option(CALL, {60: 141})
    (trade,) = trades_of(run(option_setup()))
    assert (trade["symbol"], trade["side"], trade["quantity"]) == (CALL, "buy", 65)
    assert (clock(trade["entry_time"]), trade["entry_price"]) == ("09:40", 100)
    (exit_,) = trade["exits"]
    # A target order fills at the target, or at the open when that is better.
    assert (exit_["reason"], clock(exit_["time"]), exit_["price"]) == ("target", "10:15", 141)
    assert trade["gross"] == pytest.approx(41 * 65)


def test_a_sell_signal_buys_a_put_and_gains_when_the_put_rises(market: Market):
    market.index({20: 24_960})
    market.option("NIFTY29DEC2625000CE", {})
    market.option("NIFTY29DEC2624950PE", {60: 150})
    (trade,) = trades_of(run(option_setup()))
    assert (trade["symbol"], trade["side"]) == ("NIFTY29DEC2624950PE", "buy")
    assert trade["gross"] == pytest.approx(50 * 65)


def test_option_charges_are_what_the_rate_card_says_for_options(market: Market):
    market.option("NIFTY29DEC2625000CE", {})
    market.option(CALL, {60: 141})
    (trade,) = trades_of(run(option_setup()))
    charge = {kind: past_test.charges(kind) for kind in ("stock", "option")}
    paid, got = 100 * 65, 141 * 65
    owed = {kind: each("BUY", paid) + each("SELL", got) for kind, each in charge.items()}
    assert trade["charges"] == pytest.approx(owed["option"])
    # Options pay flat brokerage on each order and more tax on the sale than shares do.
    assert owed["option"] > owed["stock"] + 20


def test_the_stop_follows_the_option_and_not_the_index(market: Market):
    market.option("NIFTY29DEC2625000CE", {})
    market.option(CALL, {60: 79})
    (trade,) = trades_of(run(option_setup()))
    (exit_,) = trade["exits"]
    assert (exit_["reason"], exit_["price"]) == ("stop", 79)


def test_judged_on_the_index_it_sells_at_the_option_price_of_that_minute(market: Market):
    setup = option_setup(judge_by="index")
    setup["exits"]["stop"].update(type="points", value=30)
    setup["exits"]["target"]["on"] = False
    market.index({20: 25_040, 90: 25_000})
    market.option("NIFTY29DEC2625000CE", {})
    # The option losing 60% alone closes nothing, because the index decides.
    market.option(CALL, {60: 40, 90: 70})
    (trade,) = trades_of(run(setup))
    (exit_,) = trade["exits"]
    assert (exit_["reason"], clock(exit_["time"]), exit_["price"]) == ("stop", "10:45", 70)
    assert trade["gross"] == pytest.approx(-30 * 65)


def test_it_is_closed_the_same_day_at_the_options_own_price(market: Market):
    market.option("NIFTY29DEC2625000CE", {})
    market.option(CALL, {350: 111, 355: 113})
    (trade,) = trades_of(run(option_setup()))
    (exit_,) = trade["exits"]
    assert (exit_["reason"], clock(exit_["time"]), exit_["price"]) == ("square_off", "15:10", 113)


def test_the_closing_time_takes_that_minutes_opening_price(market: Market, monkeypatch):
    market.option("NIFTY29DEC2625000CE", {})
    market.option(CALL, {355: 113})
    plain = history_service.get_history

    def moving(symbol: str, *asked: Any, **more: Any) -> tuple[bool, dict[str, Any], int]:
        ok, reply, code = plain(symbol, *asked, **more)
        if symbol == CALL:
            for row in reply["data"][355:356]:
                row.update(open=113, high=113, low=108, close=108)
        return ok, reply, code

    monkeypatch.setattr(history_service, "get_history", moving)
    (trade,) = trades_of(run(option_setup()))
    assert trade["exits"][0]["price"] == 113


def test_a_worse_price_is_paid_on_both_orders(market: Market):
    market.option("NIFTY29DEC2625000CE", {})
    market.option(CALL, {})
    (trade,) = trades_of(run(option_setup(), worse_pct=1))
    assert (trade["entry_price"], trade["exits"][0]["price"]) == (101, 99)


# --- Which contract, how many lots, and why not -------------------------------------


def test_the_next_expiry_and_a_strike_away_are_followed(market: Market):
    market.option("NIFTY05JAN2725000CE", {})
    market.option("NIFTY05JAN2725150CE", {})
    (trade,) = trades_of(run(option_setup(expiry="next", steps=2)))
    assert trade["symbol"] == "NIFTY05JAN2725150CE"


@pytest.mark.parametrize(
    ("start", "bought"), [(25_040, "NIFTY29DEC2625300CE"), (24_960, "NIFTY29DEC2624700PE")]
)
def test_by_price_it_finds_the_nearest_with_few_downloads(market: Market, start, bought):
    market.index({20: start})
    for strike in STRIKES:
        away = strike - 25_000
        market.option(contracts.symbol_of("NIFTY", NEAR, strike, "CE"), {}, start=210 - away / 5)
        market.option(contracts.symbol_of("NIFTY", NEAR, strike, "PE"), {}, start=210 + away / 5)
    (trade,) = trades_of(run(option_setup(strike="premium", premium=152)))
    assert (trade["symbol"], trade["entry_price"]) == (bought, 150)
    assert len({symbol for symbol, _start, _end in market.asked if symbol != "NIFTY"}) <= 13


def test_lots_that_cost_more_than_the_money_are_not_bought(market: Market):
    market.option("NIFTY29DEC2625000CE", {})
    market.option(CALL, {})
    setup = option_setup()
    setup["quantity"].update(capital=6_499)
    test = run(setup)
    assert trades_of(test) == []
    assert missed_of(test) == {"lots_cost_more": 1}
    setup["quantity"].update(capital=6_500)
    assert len(trades_of(run(setup))) == 1


@pytest.mark.parametrize(
    "rule", [{"premium_max": 99}, {"premium_min": 101}, {"min_oi": 1_001}, {"min_volume": 16_251}]
)
def test_an_option_the_setup_does_not_allow_is_not_bought(market: Market, rule):
    market.option("NIFTY29DEC2625000CE", {})
    market.option(CALL, {})
    test = run(option_setup(**rule))
    assert trades_of(test) == []
    assert missed_of(test) == {"no_option": 1}


@pytest.mark.parametrize(
    "rule", [{"premium_max": 100}, {"premium_min": 100}, {"min_oi": 1_000}, {"min_volume": 16_250}]
)
def test_an_option_at_the_allowed_figure_is_bought(market: Market, rule):
    # 25 minutes of 650 had traded by 9:40, and 1,000 were open when the day began.
    market.option("NIFTY29DEC2625000CE", {})
    market.option(CALL, {})
    assert len(trades_of(run(option_setup(**rule)))) == 1


def test_nothing_is_bought_after_the_last_time_on_expiry_day(market: Market, monkeypatch):
    expiry_day = date(2026, 12, 29)
    now = datetime(2026, 12, 30, 12, tzinfo=IST)
    for module in (past_test, past_candles):
        monkeypatch.setattr(module, "now_ist", lambda: now)
    market.index({}, date(2026, 12, 28))
    market.index({240: 25_040}, expiry_day)
    market.option("NIFTY29DEC2625000CE", {}, expiry_day)
    market.option(CALL, {}, expiry_day)
    test = run(option_setup())
    assert trades_of(test) == []
    assert missed_of(test) == {"no_option": 1}
    assert len(trades_of(run(option_setup(last_entry_expiry="14:00")))) == 1


# --- More lots, turning round, and the limit on open options -------------------------


def test_more_lots_join_a_winning_trade_and_all_close_together(market: Market):
    setup = option_setup()
    setup["exits"]["add"].update(on=True, times=1, lots=2, after=1)
    setup["exits"]["target"].update(value=60)
    market.option("NIFTY29DEC2625000CE", {})
    market.option(CALL, {60: 125, 120: 170})
    (trade,) = trades_of(run(setup))
    ((moment, price, quantity),) = [
        (each["time"], each["price"], each["quantity"]) for each in trade["more"]
    ]
    assert (price, quantity) == (125, 130)
    assert clock(moment) == "10:15"
    assert trade["quantity"] == 195
    assert trade["entry_price"] == pytest.approx((100 * 65 + 125 * 130) / 195, abs=0.01)
    assert sum(each["quantity"] for each in trade["exits"]) == 195
    assert trade["gross"] == pytest.approx(70 * 65 + 45 * 130)


@pytest.mark.parametrize(("last", "buys"), [("13:00", 0), ("14:00", 1)])
def test_no_more_lots_are_bought_after_the_last_time_on_expiry_day(
    market: Market, monkeypatch, last, buys
):
    now = datetime(2026, 12, 30, 12, tzinfo=IST)
    for module in (past_test, past_candles):
        monkeypatch.setattr(module, "now_ist", lambda: now)
    market.index({}, date(2026, 12, 28))
    market.index({180: 25_040}, NEAR)
    market.option("NIFTY29DEC2625000CE", {}, NEAR)
    # Bought at 12:20; it has gained enough for more at 13:15.
    market.option(CALL, {240: 125}, NEAR)
    setup = option_setup(last_entry_expiry=last)
    setup["exits"]["add"].update(on=True, times=1, lots=1, after=1)
    (trade,) = trades_of(run(setup))
    assert len(trade.get("more") or []) == buys


@pytest.mark.parametrize("flip", [True, False])
def test_an_opposite_signal_buys_the_other_side_only_when_asked(market: Market, flip):
    setup = option_setup()
    setup["option"]["flip"] = flip
    setup["exits"]["opposite"].update(
        on=True, rule="price_average", values={"type": "ema", "length": 10}
    )
    setup["limits"]["wait"]["on"] = False
    setup = parse_setup(setup, "option")
    market.index({20: 25_040, 120: 24_900})
    market.option("NIFTY29DEC2625000CE", {})
    market.option(CALL, {})
    market.option("NIFTY29DEC2624900PE", {})
    trades = trades_of(run(setup))
    assert trades[0]["exits"][0]["reason"] == "opposite"
    after = [trade["symbol"] for trade in trades[1:]]
    if flip:
        assert after[0] == "NIFTY29DEC2624900PE"
        assert trades[1]["entry_time"] == trades[0]["exits"][0]["time"] + 60
    else:
        assert all(
            trade["why"] != "the opposite signal closed the trade before it" for trade in trades[1:]
        )


def test_the_limit_on_open_options_closes_them(market: Market):
    setup = option_setup()
    setup["exits"]["stop"]["value"] = 50
    setup["limits"]["open_loss"].update(on=True, by="percent", percent=10)
    market.option("NIFTY29DEC2625000CE", {})
    market.option(CALL, {60: 91, 90: 90})
    (trade,) = trades_of(run(setup))
    (exit_,) = trade["exits"]
    assert (exit_["reason"], clock(exit_["time"]), exit_["price"]) == ("day_limit", "10:45", 90)


# --- Days and prices that cannot be trusted ------------------------------------------


def test_expired_options_leave_their_day_out_and_say_so(market: Market):
    market.option("NIFTY29DEC2625000CE", {})
    market.option(CALL, {})
    market.index({}, BEFORE)
    test = run(option_setup(), days=2)
    assert len(trades_of(test)) == 1
    assert test["result"]["checks"]["days_left_out"] == [
        {"date": BEFORE.isoformat(), "why": "expired"}
    ]


def test_a_test_with_only_expired_options_is_refused(market: Market):
    test = run(option_setup())
    assert test["status"] == "failed"
    assert "have expired" in test["problem"]


def test_a_day_without_nses_file_is_left_out(market: Market):
    market.unpublished = {DAY}
    test = run(option_setup())
    assert test["status"] == "failed"
    assert "has not published its option file" in test["problem"]


def test_an_option_whose_prices_differ_from_nses_is_not_traded(market: Market):
    market.option("NIFTY29DEC2625000CE", {})
    market.option(CALL, {60: 141})
    market.nse[CALL, DAY] = {"HghPric": 160}
    test = run(option_setup())
    assert test["status"] == "failed"
    assert "1 of 1 signals" in test["problem"]
    assert "no right prices" in test["problem"]
    # The trader is told which price differs, and by how much.
    assert f"the highest price of {CALL} on 2026-12-24 is 141.00 at your broker" in test["problem"]
    assert "160.00 at NSE" in test["problem"]


def test_an_index_that_differs_from_nses_close_is_not_traded(market: Market):
    market.option("NIFTY29DEC2625000CE", {})
    for strike in STRIKES:
        for kind in ("CE", "PE"):
            symbol = contracts.symbol_of("NIFTY", NEAR, strike, kind)
            market.nse[symbol, DAY] = {"UndrlygPric": 25_300}
    # The later expiry's lines come last in the file, so they hold the figure that is read.
    for strike in STRIKES:
        for kind in ("CE", "PE"):
            symbol = contracts.symbol_of("NIFTY", LATER, strike, kind)
            market.nse[symbol, DAY] = {"UndrlygPric": 25_300}
    test = run(option_setup())
    assert test["status"] == "failed"
    assert "differ from NSE's" in test["problem"]


def test_sensex_is_refused_with_its_reason(market: Market):
    test = run(option_setup(index="SENSEX"))
    assert test["status"] == "failed"
    assert "SENSEX options trade on BSE" in test["problem"]


@pytest.mark.parametrize(
    ("price", "high", "what"),
    [(2, 2.25, None), (2, 2.3, "high"), (100, 105, None), (100, 105.5, "high")],
)
def test_an_option_may_be_a_quarter_rupee_or_five_percent_off(price, high, what):
    candles = past_candles.clean(rows_of(DAY, [float(price)] * MINUTES), 1)
    listed = Listed("X", 1, 65, high, price, price, 1, 1)
    problem = check_option(candles, listed, MINUTES)
    assert (problem and problem.what) == what


def test_missing_minutes_count_in_a_busy_option():
    candles = past_candles.clean(rows_of(DAY, [100.0] * (MINUTES - 6)), 1)
    busy = Listed("X", 1, 65, 100, 100, 100, 20_000, 1)
    problem = check_option(candles, busy, MINUTES)
    assert problem is not None and problem.what == "minutes"
    quiet = Listed("X", 1, 65, 100, 100, 100, 10, 1)
    assert check_option(candles, quiet, MINUTES) is None


def test_trades_after_the_index_has_closed_are_part_of_an_options_day(market: Market):
    # NSE's figures count trading until 15:45, so the broker's last minutes have to be kept too.
    market.option("NIFTY29DEC2625000CE", {})
    prices = [100.0] * MINUTES + [130.0] * 15
    market.rows[CALL] = {DAY: prices}
    (trade,) = trades_of(run(option_setup()))
    assert trade["symbol"] == CALL
    # The trade itself still ends at its own closing time.
    assert clock(trade["exits"][0]["time"]) == "15:10"


def test_option_prices_saved_without_the_last_minutes_are_read_again(market: Market):
    short = [100.0] * MINUTES
    market.rows[CALL] = {DAY: short}
    stock = ("NFO", CALL, 1)
    first = past_candles.load(stock, DAY, DAY, "key")
    assert first is not None and len(first) == MINUTES
    market.rows[CALL] = {DAY: short + [130.0] * 15}
    again = past_candles.load(stock, DAY, DAY, "key")
    assert again is not None and len(again) == MINUTES + 15
    # Once it has expired the broker has nothing more, and what was saved is still used.
    market.expired.add(CALL)
    kept = past_candles.load(stock, DAY, DAY, "key")
    assert kept is not None and len(kept) == MINUTES + 15


def test_one_unread_option_beside_trades_is_named_and_not_a_refusal(market: Market):
    market.index({20: 25_040}, BEFORE)
    market.option("NIFTY29DEC2625000CE", {})
    market.option("NIFTY29DEC2625000CE", {}, BEFORE)
    market.option(CALL, {})
    market.option(CALL, {}, BEFORE)
    market.nse[CALL, BEFORE] = {"HghPric": 160}
    test = run(option_setup(), days=2)
    assert len(trades_of(test)) == 1
    assert [each["symbol"] for each in test["result"]["checks"]["left_out"]] == [CALL]


# --- NSE's file ----------------------------------------------------------------------


def test_the_file_of_another_day_is_refused(market: Market):
    with pytest.raises(NseDataError, match="another day"):
        option_days.parse_file(market.fetch_file(DAY), BEFORE)


def test_a_file_that_is_not_a_zip_is_refused():
    with pytest.raises(NseDataError, match="could not be read"):
        option_days.parse_file(b"<html>", DAY)


def test_a_file_is_downloaded_once(market: Market, monkeypatch):
    found = option_days.load([DAY], lambda *_counts: None)
    monkeypatch.setattr(option_days, "fetch_file", lambda _day: pytest.fail("asked again"))
    again = option_days.load([DAY], lambda *_counts: None)
    assert again == found
    day = found["NIFTY", DAY]
    assert day.expiries() == [NEAR, LATER]
    assert day.contracts[NEAR, "CE"][0] == Listed(
        "NIFTY29DEC2624000CE", 24_000, 65, 0, 0, 0, 10, 1000
    )


# --- The request, and the evening's saving --------------------------------------------


def test_options_take_no_chosen_stocks_and_no_rule_comparison():
    setups = {"A": option_setup()}
    asked = {"days": 1, "symbols": [], "worse_pct": 0}
    assert wanted.parse_request(asked, setups, "option").kind == "option"
    with pytest.raises(SetupError, match="no stocks"):
        wanted.parse_request({**asked, "symbols": ["SBIN"]}, setups, "option")
    with pytest.raises(SetupError, match="stock strategies"):
        wanted.parse_request({**asked, "days": 30, "compare": True}, setups, "option")


@pytest.fixture
def evening(market: Market, monkeypatch: pytest.MonkeyPatch) -> Market:
    """24 December at 16:15, with one option setup saved."""
    now = datetime(2026, 12, 24, 16, 15, tzinfo=IST)
    for module in (past_candles, schedule):
        monkeypatch.setattr(module, "now_ist", lambda: now)
    monkeypatch.setattr(schedule, "_options_saved", {})
    monkeypatch.setattr(contracts, "expiries", lambda _index, _today: [NEAR, LATER])
    monkeypatch.setattr(
        option_symbol_service, "get_available_strikes", lambda *_asked: [float(s) for s in STRIKES]
    )
    for strike in STRIKES:
        for kind in ("CE", "PE"):
            market.option(contracts.symbol_of("NIFTY", NEAR, strike, kind), {60: 141})
    trade_setups_db.save_setup("me", "option", "Mine", option_setup(), STAMP)
    return market


def test_saved_prices_replay_an_option_after_it_has_expired(evening: Market):
    schedule.save_options_tick()
    # 25,000 to 25,040 is two strikes, with ten more on each side, calls and puts.
    saved = {symbol for symbol, _start, _end in evening.asked if symbol != "NIFTY"}
    assert len(saved) == 2 * 22
    evening.expired = set(evening.rows) - {"NIFTY"}
    (trade,) = trades_of(run(option_setup()))
    assert (trade["symbol"], trade["exits"][0]["price"]) == (CALL, 141)


def test_the_saving_happens_once_a_day(evening: Market):
    schedule.save_options_tick()
    count = len(evening.asked)
    assert count > 0
    schedule.save_options_tick()
    assert len(evening.asked) == count


@pytest.mark.parametrize(
    ("moment", "wanted"),
    [
        (datetime(2026, 12, 24, 16, 14, tzinfo=IST), True),
        (datetime(2026, 12, 26, 16, 15, tzinfo=IST), True),
        (datetime(2026, 12, 24, 16, 15, tzinfo=IST), False),
    ],
    ids=["before 16:15", "a Saturday", "switched off"],
)
def test_nothing_is_saved_when_it_should_not_be(evening: Market, monkeypatch, moment, wanted):
    monkeypatch.setattr(schedule, "now_ist", lambda: moment)
    trade_desk_db.save_settings("me", {"save_options": wanted})
    schedule.save_options_tick()
    assert evening.asked == []


def test_a_broker_that_is_logged_out_is_tried_again(evening: Market, monkeypatch):
    logged_out = lambda *_asked, **_more: (False, {"message": "log in"}, 403)  # noqa: E731
    with monkeypatch.context() as away:
        away.setattr(history_service, "get_history", logged_out)
        schedule.save_options_tick()
    assert evening.asked == []
    schedule.save_options_tick()
    assert len(evening.asked) > 0


def test_options_and_stocks_are_kept_apart_when_old_candles_go(monkeypatch):
    monkeypatch.setattr(trade_setups_db, "KEEP_CANDLES", 2)
    monkeypatch.setattr(trade_setups_db, "KEEP_OPTION_CANDLES", 3)
    for exchange in ("NSE", "NFO"):
        for number in range(5):
            trade_setups_db.save_candles(
                (exchange, f"{exchange}{number}", 1),
                (DAY, DAY),
                b"",
                STAMP + timedelta(minutes=number),
            )
    trade_setups_db.drop_old_candles()
    kept = [
        name
        for exchange in ("NSE", "NFO")
        for name in (f"{exchange}{number}" for number in range(5))
        if trade_setups_db.get_candles(exchange, name, 1) is not None
    ]
    assert kept == ["NSE3", "NSE4", "NFO2", "NFO3", "NFO4"]


def test_a_put_is_looked_for_from_the_other_end():
    """Halving a list of puts must move the other way from halving a list of calls."""
    listed = [Listed(str(at), at, 65, 0, 0, 0, 0, 0) for at in range(51)]

    class Prices(option_test.Contracts):
        def __init__(self, rising: bool) -> None:
            self.option = {"premium": 20}
            self.rising = rising

        def _price_at(self, one: Listed, _day: date, _moment: int) -> float | None:
            return one.strike if self.rising else 50 - one.strike

    call = Prices(rising=False)._by_price(listed, Side.BUY, DAY, 0)
    put = Prices(rising=True)._by_price(listed, Side.SELL, DAY, 0)
    assert call is not None and put is not None
    assert (call.strike, put.strike) == (30, 20)
    assert np.isclose(call.strike + put.strike, 50)
