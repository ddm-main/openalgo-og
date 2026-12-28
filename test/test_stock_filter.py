"""The Stock Trading filters: what qualifies, NSE's file, the scan, its clock and the routes."""

import io
import zipfile
from datetime import date, datetime, timedelta

import pytest

from database import stock_filter_db as store
from database import trade_desk_db
from services.stock_filter import filters, nse_daily, scan, schedule, week
from services.stock_filter.clock import IST

USER = "stock_filter_user"
#: Thursday 24 December 2026, a trading day; the 25th is a holiday.
SCAN_DAY = date(2026, 12, 24)
NINE_THIRTY = datetime(2026, 12, 24, 9, 30, 5, tzinfo=IST)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    store.init_db()
    trade_desk_db.init_db()
    monkeypatch.setattr(trade_desk_db, "trades_between", lambda *_args: [])
    monkeypatch.setattr(trade_desk_db, "active_trades", lambda _user: [])

    def wipe():
        store.db_session.rollback()
        for table in reversed(store.Base.metadata.sorted_tables):
            store.db_session.execute(table.delete())
        store.db_session.commit()
        store.db_session.remove()

    wipe()
    monkeypatch.setattr(schedule, "_last_load", None)
    monkeypatch.setattr(schedule.keep_awake, "hold", lambda _wanted: None)
    yield
    wipe()


def config(**changes):
    raw = filters.default_config().to_dict()
    for key, value in changes.items():
        if key in raw["filters"]:
            raw["filters"][key].update(value)
        else:
            raw[key] = value
    return filters.parse_config(raw)


def daily(**changes):
    values = {
        "symbol": "ABC",
        "name": "ABC LTD",
        "market_cap": 2000 * filters.CRORE,
        "average_volume": 1000.0,
        "average_traded_value": 20.0 * filters.CRORE,
        "moving_average": 100.0,
        "high_52w": 110.0,
        "low_52w": 50.0,
        "in_fno": False,
    }
    return filters.DailyFigures(**{**values, **changes})


def quote(price=106.0, previous_close=100.0, open_price=101.0, volume=1500):
    return filters.Quote(price, previous_close, open_price, volume)


# --- The rules -------------------------------------------------------------


@pytest.mark.parametrize(
    ("price", "side"),
    [(105.0, None), (105.01, "buy"), (95.0, None), (94.99, "sell"), (100.0, None)],
)
def test_day_change_must_be_more_than_five_percent_either_way(price, side):
    assert filters.side_before_volume(daily(), quote(price), config()) == side


@pytest.mark.parametrize(
    ("previous", "price", "listed"),
    [(45, 49.99, False), (45, 50, True), (4500, 5000, True), (4500, 5000.05, False)],
)
def test_price_range_includes_both_ends(previous, price, listed):
    assert (
        filters.side_before_volume(daily(), quote(price, previous), config()) == "buy"
    ) is listed


def test_market_cap_must_be_above_the_limit_and_known():
    crore = filters.CRORE
    assert not filters.passes_daily(daily(market_cap=1000 * crore), config())
    assert filters.passes_daily(daily(market_cap=1000 * crore + 1), config())
    assert not filters.passes_daily(daily(market_cap=None), config())


def test_volume_must_be_above_the_average_and_the_average_known():
    assert not filters.volume_passes(1000, 1000.0, config())
    assert filters.volume_passes(1001, 1000.0, config())
    assert not filters.volume_passes(1001, None, config())
    assert not filters.volume_passes(1999, 1000.0, config(volume={"times": 2}))


def test_direction_leaves_the_other_side_out():
    assert filters.side_before_volume(daily(), quote(94), config(direction="buy")) is None
    assert filters.side_before_volume(daily(), quote(94), config(direction="sell")) == "sell"


@pytest.mark.parametrize(
    ("changes", "figures", "today", "side"),
    [
        ({"gap": {"on": True}}, {}, quote(open_price=102.01), "buy"),
        ({"gap": {"on": True}}, {}, quote(open_price=102.0), None),
        ({"gap": {"on": True}}, {}, quote(open_price=None), None),
        ({"gap": {"on": True}}, {}, quote(94, open_price=97.9), "sell"),
        ({"year_range": {"on": True}}, {"high_52w": 111.0}, quote(), "buy"),
        ({"year_range": {"on": True}}, {"high_52w": 112.0}, quote(), None),
        ({"year_range": {"on": True}}, {"low_52w": 90.0}, quote(94), "sell"),
        ({"year_range": {"on": True}}, {"high_52w": None}, quote(), None),
        ({"moving_average": {"on": True}}, {"moving_average": 106.0}, quote(), None),
        ({"moving_average": {"on": True}}, {"moving_average": 105.0}, quote(), "buy"),
        ({"moving_average": {"on": True}}, {"moving_average": None}, quote(), None),
        ({"fno_only": {"on": True}}, {"in_fno": False}, quote(), None),
        ({"fno_only": {"on": True}}, {"in_fno": True}, quote(), "buy"),
        ({"traded_value": {"on": True}}, {"average_traded_value": None}, quote(), None),
    ],
)
def test_optional_filters(changes, figures, today, side):
    assert filters.side_before_volume(daily(**figures), today, config(**changes)) == side


@pytest.mark.parametrize(
    "changes",
    [
        {"direction": "up"},
        {"scan_time": "9:30"},
        {"scan_time": "09:19"},
        {"last_entry_time": "09:30"},
        {"recheck_minutes": 4},
        {"recheck_minutes": True},
        {"recheck_minutes": 15.0},
        {"price": {"min": "50"}},
        {"price": {"min": 6000}},
        {"price": {"on": "false"}},
        {"day_change": {"min_pct": float("nan")}},
        {"moving_average": {"days": 61}},
        {"volume": {"extra": 1}},
    ],
)
def test_a_wrong_setting_is_refused(changes):
    with pytest.raises(filters.FilterConfigError):
        config(**changes)


def test_all_filters_off_is_refused():
    with pytest.raises(filters.FilterConfigError, match="at least one"):
        config(**{key: {"on": False} for key in filters.FILTERS})


# --- NSE's file ------------------------------------------------------------

PD_HEADER = (
    "MKT,SERIES,SYMBOL,SECURITY,PREV_CL_PR,OPEN_PRICE,HIGH_PRICE,LOW_PRICE,CLOSE_PRICE,"
    "NET_TRDVAL,NET_TRDQTY,IND_SEC,CORP_IND,TRADES,HI_52_WK,LO_52_WK"
)
MCAP_HEADER = (
    "Trade Date,Symbol,Series,Security Name,Category,Last Trade Date,Face Value(Rs.),"
    "Issue Size,Close Price/Paid up value(Rs.),Market Cap(Rs.)              "
)


BC_HEADER = (
    "SERIES,SYMBOL,SECURITY,RECORD_DT,BC_STRT_DT,BC_END_DT,EX_DT,ND_STRT_DT,ND_END_DT,PURPOSE"
)


def nse_zip(prices, caps, actions=()):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("pd24122026.csv", "\n".join([PD_HEADER, *prices]))
        archive.writestr("mcap24122026.csv", "\n".join([MCAP_HEADER, *caps]))
        archive.writestr("bc24122026.csv", "\n".join([BC_HEADER, *actions]))
    return buffer.getvalue()


def price_row(symbol, series="EQ", close="  106.00", volume="1500"):
    return f"N,{series},{symbol},{symbol} LTD,  100.00,101,107,99,{close},159000.5,{volume},N, ,9,110,0.00"


def cap_row(symbol, series="EQ", day="24 DEC 2026"):
    return (
        f"{day},{symbol},{series},{symbol} LTD   ,Listed    ,{day}, 1.00, 10, 106, 20000000000.00  "
    )


def test_nse_file_keeps_only_company_shares_in_the_eq_series(monkeypatch):
    monkeypatch.setattr(nse_daily, "_MIN_SHARES", 1)
    content = nse_zip(
        [
            price_row("GOOD"),
            price_row("FUND"),  # an exchange traded fund: no market cap row
            price_row("SURV", "BE"),
            price_row("BLANK", close=" "),
        ],
        [cap_row("GOOD"), cap_row("SURV", "BE"), cap_row("BLANK")],
    )

    assert nse_daily.parse_file(content, SCAN_DAY).shares == [
        {
            "symbol": "GOOD",
            "name": "GOOD LTD",
            "previous_close": 100.0,
            "open": 101.0,
            "close": 106.0,
            "volume": 1500,
            "traded_value": 159000.5,
            "high_52w": 110.0,
            "low_52w": None,
            "market_cap": 20_000_000_000.0,
        }
    ]


@pytest.mark.parametrize(
    "content",
    [
        b"<html>blocked</html>",
        nse_zip([price_row("GOOD")], [cap_row("GOOD", day="23 DEC 2026")]),
        nse_zip([price_row("GOOD")], [cap_row("GOOD")]),
    ],
    ids=["not a zip", "another day", "too few shares"],
)
def test_a_file_that_is_not_the_days_full_file_is_refused(content):
    with pytest.raises(nse_daily.NseDataError):
        nse_daily.parse_file(content, SCAN_DAY)


def test_splits_and_bonuses_are_read_and_dividends_are_not(monkeypatch):
    monkeypatch.setattr(nse_daily, "_MIN_SHARES", 1)

    def action(symbol, purpose, series="EQ"):
        return f"{series},{symbol},{symbol} LTD,2026-12-29,,,2026-12-29,,,{purpose}"

    actions = [
        action("SBCL", "BONUS 2:1"),
        action("STYLAMIND", "FVSPLT FRM RS 5 TO RE 1"),
        action("IOC", "INT DIV - RS 3 PER SH"),
        action("OTHER", "BONUS 1:1", "BE"),
    ]
    file = nse_daily.parse_file(nse_zip([price_row("GOOD")], [cap_row("GOOD")], actions), SCAN_DAY)

    ex_date = date(2026, 12, 29)
    assert file.price_changes == {
        ("SBCL", ex_date, "BONUS 2:1"),
        ("STYLAMIND", ex_date, "FVSPLT FRM RS 5 TO RE 1"),
    }


def share(symbol="ABC", volume=1000, close=100.0, previous_close=99.0):
    return {
        "symbol": symbol,
        "name": f"{symbol} LTD",
        "previous_close": previous_close,
        "open": 100.0,
        "close": close,
        "volume": volume,
        "traded_value": 20.0 * filters.CRORE,
        "high_52w": 200.0,
        "low_52w": 10.0,
        "market_cap": 2000.0 * filters.CRORE,
    }


def load_days(newest, count, shares=None):
    """``count`` loaded trading days up to ``newest``, newest first."""
    days: list[date] = []
    day = newest
    while len(days) < count:
        store.save_day(day, shares or [share()], datetime(2026, 12, 24, 19))
        days.append(day)
        day = nse_daily.prev_trading_day(day)
    return days


def test_loading_fetches_only_what_is_missing_and_marks_an_unknown_closure(monkeypatch):
    monkeypatch.setattr(nse_daily, "_PAUSE_BETWEEN_FILES", 0)
    now = datetime(2026, 12, 24, 20, tzinfo=IST)
    days = load_days(SCAN_DAY, 10)
    store.db_session.query(store.NseDailyFile).filter_by(trade_date=days[3]).delete()
    store.db_session.commit()
    asked = []

    def fetch(day):
        asked.append(day)
        if day == days[3]:
            raise nse_daily.NotPublished("none")
        return b""

    monkeypatch.setattr(nse_daily, "fetch_file", fetch)
    monkeypatch.setattr(
        nse_daily, "parse_file", lambda _content, _day: nse_daily.DayFile([share()], set(), {})
    )

    assert nse_daily.load_missing(now) == 23
    assert asked[0] == days[3]
    assert not set(asked) & set(days[:3] + days[4:])
    loaded = store.loaded_dates()
    assert loaded[days[3]] == 0
    assert days[3] not in nse_daily.sessions_back_from(SCAN_DAY, 31, loaded)
    assert nse_daily.load_missing(now) == 0


def test_the_newest_day_not_out_yet_is_reported_and_not_marked_closed(monkeypatch):
    def fetch(_day):
        raise nse_daily.NotPublished("NSE has not published it")

    monkeypatch.setattr(nse_daily, "fetch_file", fetch)

    with pytest.raises(nse_daily.NotPublished):
        nse_daily.load_missing(datetime(2026, 12, 24, 20, tzinfo=IST))
    assert store.loaded_dates() == {}


def test_a_day_that_fails_to_store_leaves_the_old_figures():
    store.save_day(SCAN_DAY, [share()], datetime(2026, 12, 24, 19))
    with pytest.raises(Exception, match="(?i)unique|integrity"):
        store.save_day(SCAN_DAY, [share(), share()], datetime(2026, 12, 24, 20))
    assert store.loaded_dates() == {SCAN_DAY: 1}
    assert [row.symbol for row in store.shares_on(SCAN_DAY)] == ["ABC"]


def test_a_newly_listed_share_has_no_average():
    days = load_days(date(2026, 12, 23), 30)
    for day in days[:19]:
        store.save_day(day, [share(), share("NEW")], datetime(2026, 12, 24, 19))
    found = nse_daily.basis(days[0], days, nse_daily.Back(20), frozenset(), days[0]).figures
    assert found["ABC"].average_volume == 1000.0
    assert found["NEW"].average_volume is None
    assert found["NEW"].moving_average is None


def test_a_share_is_left_out_while_a_bonus_is_inside_the_days_it_is_judged_on():
    days = load_days(date(2026, 12, 23), 30)
    first_day, last_day = days[-1], days[0]

    def judged(ex_date, day=SCAN_DAY):
        store.db_session.query(store.NsePriceChange).delete()
        store.save_day(last_day, [share()], at(19, 0), [("ABC", ex_date, "BONUS 2:1")])
        return (
            "ABC" in nse_daily.basis(last_day, days, nse_daily.Back(20), frozenset(), day).figures
        )

    assert judged(first_day) is True
    assert judged(first_day + timedelta(days=1)) is False
    assert judged(SCAN_DAY) is False
    assert judged(SCAN_DAY + timedelta(days=1)) is True


# --- The scan --------------------------------------------------------------


@pytest.fixture
def broker(monkeypatch):
    """A broker whose prices the test sets, on SCAN_DAY at 9:30 with NSE's days loaded."""
    symbols = ["FULL", "TIME", "QUIET", "FLAT"]
    load_days(date(2026, 12, 23), 31, [share(symbol) for symbol in symbols])

    class Broker:
        now = NINE_THIRTY
        prices = {
            "FULL": {"ltp": 106.0, "prev_close": 100.0, "open": 101.0, "volume": 1001},
            "TIME": {"ltp": 94.0, "prev_close": 100.0, "open": 99.0, "volume": 201},
            "QUIET": {"ltp": 106.0, "prev_close": 100.0, "open": 101.0, "volume": 200},
            "FLAT": {"ltp": 101.0, "prev_close": 100.0, "open": 101.0, "volume": 5000},
        }
        asked_history: list[str] = []

        def quotes(self, _symbols, _key):
            found = {name: scan._quote(row) for name, row in self.prices.items()}
            return {name: row for name, row in found.items() if row is not None}

        def usual(self, symbol, _now, _key):
            self.asked_history.append(symbol)
            return 200.0

    fake = Broker()
    fake.asked_history = []
    monkeypatch.setattr(scan, "now_ist", lambda: fake.now)
    monkeypatch.setattr(scan, "live_quotes", fake.quotes)
    monkeypatch.setattr(scan, "_usual_volume_by_now", fake.usual)
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(scan, "listed_symbols", lambda _exchange, _column: frozenset(symbols))
    return fake


def day_list_of(day=SCAN_DAY):
    found = store.get_list(USER, day)
    assert found is not None
    return found


def listed():
    found = day_list_of()
    return {stock["symbol"]: (stock["side"], stock["volume_rule"]) for stock in found["stocks"]}


def test_first_scan_lists_by_full_day_volume_or_the_usual_by_now(broker):
    scan.run_scan(USER, first=True)

    assert listed() == {"FULL": ("buy", "full_day"), "TIME": ("sell", "by_time")}
    # FLAT fails on day change, so no past volume is asked for it.
    assert broker.asked_history == ["QUIET", "TIME"]
    found = day_list_of()
    assert (found["checked"], found["not_checked"], found["problem"]) == (4, 0, None)


def test_a_later_check_adds_a_stock_only_past_its_full_average(broker):
    scan.run_scan(USER, first=True)
    broker.prices = {
        **broker.prices,
        "FULL": {"ltp": 100.0, "prev_close": 100.0, "open": 101.0, "volume": 9000},
        "QUIET": {"ltp": 107.0, "prev_close": 100.0, "open": 101.0, "volume": 1000},
    }
    broker.now = NINE_THIRTY + timedelta(minutes=15)
    scan.run_scan(USER, first=False)
    assert "QUIET" not in listed()

    broker.prices["QUIET"] = {**broker.prices["QUIET"], "volume": 1001}
    scan.run_scan(USER, first=False)
    assert listed()["QUIET"] == ("buy", "full_day")


FELL_BACK = {"ltp": 100.0, "prev_close": 100.0, "open": 101.0, "volume": 9000}


def an_hour_later(broker, **prices):
    broker.prices = {**broker.prices, **prices}
    broker.now += timedelta(hours=1)
    scan.run_scan(USER, first=False)


def removed():
    return {row["symbol"]: row["removed"] for row in day_list_of()["stocks"]}


def test_an_update_takes_off_a_stock_that_no_longer_passes_for_the_rest_of_the_day(
    broker, monkeypatch
):
    asked = []
    monkeypatch.setattr(
        scan,
        "live_quotes",
        lambda symbols, key: asked.append(symbols) or broker.quotes(symbols, key),
    )
    scan.run_scan(USER, first=True)
    good = broker.prices["FULL"]
    an_hour_later(broker, FULL=FELL_BACK)
    assert removed() == {"FULL": True, "TIME": False}
    (full,) = [row for row in day_list_of()["stocks"] if row["symbol"] == "FULL"]
    assert full["removed_at"].hour == 10

    an_hour_later(broker, FULL=good)
    assert removed() == {"FULL": True, "TIME": False}
    # It is not even asked for again.
    assert ["FULL" in symbols for symbols in asked] == [True, True, False]


@pytest.mark.parametrize("source", ["trades_between", "active_trades"])
def test_an_update_keeps_a_stock_with_a_trade_today(broker, monkeypatch, source):
    scan.run_scan(USER, first=True)
    monkeypatch.setattr(trade_desk_db, source, lambda *_args: [{"signal_symbol": "FULL"}])
    an_hour_later(broker, FULL=FELL_BACK, TIME={**FELL_BACK, "volume": 1})
    assert removed() == {"FULL": False, "TIME": True}


def test_a_stock_traded_while_it_was_taken_off_comes_back(broker, monkeypatch):
    scan.run_scan(USER, first=True)
    an_hour_later(broker, FULL=FELL_BACK)
    monkeypatch.setattr(trade_desk_db, "trades_between", lambda *_args: [{"signal_symbol": "FULL"}])
    an_hour_later(broker)
    assert removed()["FULL"] is False


def test_an_update_keeps_a_stock_it_has_no_price_for(broker, monkeypatch):
    monkeypatch.setattr(scan, "_MOST_UNPRICED", 0.5)
    scan.run_scan(USER, first=True)
    an_hour_later(broker, FULL={"ltp": 0, "prev_close": 100.0, "volume": 1})
    assert removed() == {"FULL": False, "TIME": False}


@pytest.mark.parametrize(("usual", "gone"), [(200.0, False), (201.0, True), (None, False)])
def test_a_stock_listed_by_its_usual_volume_is_held_to_it_again(broker, monkeypatch, usual, gone):
    scan.run_scan(USER, first=True)
    monkeypatch.setattr(scan, "_usual_volume_by_now", lambda *_args: usual)
    an_hour_later(broker)
    assert removed()["TIME"] is gone


def test_a_stock_that_turned_the_other_way_is_taken_off(broker):
    scan.run_scan(USER, first=True)
    an_hour_later(broker, FULL={**broker.prices["FULL"], "ltp": 94.0})
    assert removed()["FULL"] is True
    assert listed()["FULL"][0] == "buy"


def test_a_stock_the_trader_puts_back_stays(broker):
    scan.run_scan(USER, first=True)
    an_hour_later(broker, FULL=FELL_BACK)
    assert store.set_removed(USER, SCAN_DAY, "FULL", False)
    an_hour_later(broker)
    assert removed()["FULL"] is False


def test_scan_now_judges_afresh_and_keeps_traded_stocks_and_joining_times(broker, monkeypatch):
    scan.run_scan(USER, first=True)
    good = broker.prices["FULL"]
    an_hour_later(broker, FULL=FELL_BACK)
    broker.prices = {**broker.prices, "FULL": good, "TIME": FELL_BACK}
    monkeypatch.setattr(trade_desk_db, "active_trades", lambda _user: [{"signal_symbol": "TIME"}])
    scan.run_scan(USER, first=True)
    rows = {row["symbol"]: row for row in day_list_of()["stocks"]}
    assert removed() == {"FULL": False, "TIME": False}
    assert (rows["FULL"]["joined_at"].hour, rows["TIME"]["joined_at"].hour) == (10, 9)


def test_the_largest_move_of_a_scan_comes_first(broker):
    broker.prices = {**broker.prices, "TIME": {**broker.prices["TIME"], "ltp": 90.0}}
    scan.run_scan(USER, first=True)
    assert [row["symbol"] for row in day_list_of()["stocks"]] == ["TIME", "FULL"]


# --- An install made before the hourly update -------------------------------


def test_an_older_install_gets_the_hourly_update_once(tmp_path):
    from sqlalchemy import text

    from database.engine_factory import create_db_engine

    engine = create_db_engine(f"sqlite:///{tmp_path}/old.db")
    assert store.needs_hourly_updates(engine) is False
    store.Base.metadata.create_all(engine)
    table = store.StockFilterSettings.__table__
    saved = filters.default_config().to_dict()

    def save(user, minutes):
        with engine.begin() as conn:
            conn.execute(table.delete().where(table.c.user_id == user))
            conn.execute(
                table.insert().values(
                    user_id=user,
                    config={**saved, "recheck_minutes": minutes},
                    enabled=True,
                    updated_at=at(9, 0),
                )
            )

    def minutes():
        with engine.connect() as conn:
            rows = conn.execute(table.select()).all()
        return {row.user_id: row.config["recheck_minutes"] for row in rows}

    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE stock_day_items DROP COLUMN removed_at"))
    save("shipped", 15)
    save("own", 20)
    assert store.needs_hourly_updates(engine) is True
    assert store.ensure_hourly_updates(engine) is True
    assert minutes() == {"shipped": 60, "own": 20}

    save("shipped", 15)
    assert store.ensure_hourly_updates(engine) is False
    assert minutes()["shipped"] == 15
    engine.dispose()


def test_a_removed_stock_stays_removed_when_scanned_again(broker):
    scan.run_scan(USER, first=True)
    assert not store.set_removed("someone else", SCAN_DAY, "FULL", True)
    assert not store.set_removed(USER, date(2026, 12, 23), "FULL", True)
    assert store.set_removed(USER, SCAN_DAY, "FULL", True)

    scan.run_scan(USER, first=True)

    removed = {row["symbol"]: row["removed"] for row in day_list_of()["stocks"]}
    assert removed == {"FULL": True, "TIME": False}


def test_too_many_missing_prices_makes_no_list_and_keeps_the_one_there(broker):
    scan.run_scan(USER, first=True)
    before = listed()
    broker.prices = {**broker.prices, "TIME": {"ltp": 0, "prev_close": 100.0, "volume": 1}}

    scan.run_scan(USER, first=True)

    assert "no price for 1 of 4" in day_list_of()["problem"]
    assert listed() == before


def test_missing_nse_day_refuses_the_scan(broker):
    store.db_session.query(store.NseDailyFile).filter_by(trade_date=date(2026, 12, 23)).delete()
    store.db_session.commit()

    scan.run_scan(USER, first=True)

    found = day_list_of()
    assert "23 December 2026" in found["problem"]
    assert found["scanned_at"] is None


def test_scan_refused_on_a_holiday(broker):
    broker.now = datetime(2026, 12, 26, 10, tzinfo=IST)
    scan.run_scan(USER, first=True)
    assert "closed today" in day_list_of(date(2026, 12, 26))["problem"]


def save_close(day, **closes):
    rows = [share(symbol, close=close) for symbol, close in closes.items()]
    store.save_day(day, rows, datetime(2026, 12, 24, 20, 0))


def test_a_week_is_counted_from_the_last_close_seven_days_before():
    # The 17th is seven days before the 24th; a later close is not used.
    save_close(date(2026, 12, 16), ABC=50.0)
    save_close(date(2026, 12, 17), ABC=100.0, GONE=10.0)
    save_close(date(2026, 12, 18), ABC=200.0)
    prices = {"ABC": 90.0, "NEW": 5.0}
    assert week.changes(date(2026, 12, 24), prices) == {"ABC": -10}
    # The market was closed on the 19th and the 20th.
    assert week.changes(date(2026, 12, 27), prices) == {"ABC": -55}
    assert week.changes(date(2026, 12, 24), {}) == {}


def test_a_week_is_not_told_across_a_split_or_from_too_long_ago():
    save_close(date(2026, 12, 10), ABC=100.0, XYZ=100.0)
    prices = {"ABC": 50.0, "XYZ": 50.0}
    store.db_session.add(
        store.NsePriceChange(symbol="ABC", ex_date=date(2026, 12, 15), purpose="SPLIT")
    )
    store.db_session.commit()
    assert week.changes(date(2026, 12, 24), prices) == {"XYZ": -50}
    assert week.changes(date(2026, 12, 25), prices) == {}


def candles(day, volumes):
    start = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [
        {"timestamp": int((start + timedelta(minutes=15 * index)).timestamp()), "volume": volume}
        for index, volume in enumerate(volumes)
    ]


def test_usual_volume_counts_only_candles_before_now_on_past_days():
    days = [date(2026, 11, 1) + timedelta(days=index) for index in range(20)]
    past = [candle for day in days for candle in candles(day, [100, 50, 7])]
    today = candles(SCAN_DAY, [9999])

    assert scan.average_volume_by(past + today, 9 * 60 + 30, SCAN_DAY) == 100.0
    assert scan.average_volume_by(past + today, 9 * 60 + 45, SCAN_DAY) == 150.0
    assert scan.average_volume_by(past[3:], 9 * 60 + 30, SCAN_DAY) is None


def test_trying_on_the_last_day_leaves_that_day_out_of_its_own_average():
    days = load_days(SCAN_DAY, 31)
    store.save_day(
        days[0], [share(volume=1001, close=106.0, previous_close=100.0)], datetime(2026, 12, 24, 19)
    )
    result = scan.try_on_last_day(config(), datetime(2026, 12, 26, 12, tzinfo=IST))
    assert result["trade_date"] == "2026-12-24"
    assert [(row["symbol"], row["compared_volume"]) for row in result["stocks"]] == [
        ("ABC", 1000.0)
    ]


# --- The clock -------------------------------------------------------------


def at(hour, minute):
    return datetime(2026, 12, 24, hour, minute)


def day_list(**changes):
    values = {"scanned_at": at(9, 30), "checked_at": at(9, 30), "attempted_at": at(9, 30)}
    return {**values, "problem": None, **changes}


@pytest.mark.parametrize(
    ("today", "now", "job"),
    [
        (None, at(9, 29), None),
        (None, at(9, 30), "scan"),
        (None, at(13, 0), "scan"),
        (None, at(14, 31), None),
        (day_list(), at(10, 29), None),
        (day_list(), at(10, 30), "recheck"),
        # A scan that took a while does not push the next update back.
        (day_list(checked_at=at(9, 33)), at(10, 30), "recheck"),
        (day_list(scanned_at=at(10, 20), checked_at=at(10, 20)), at(10, 30), "recheck"),
        (day_list(checked_at=at(10, 31)), at(11, 29), None),
        (day_list(checked_at=at(13, 31)), at(14, 30), "recheck"),
        (day_list(checked_at=at(13, 31)), at(14, 31), None),
        (day_list(scanned_at=None, checked_at=None, problem="x"), at(9, 31), None),
        (day_list(scanned_at=None, checked_at=None, problem="x"), at(9, 32), "scan"),
        (day_list(scanned_at=None, checked_at=None, problem=scan.WAITING), at(9, 31), "scan"),
        (day_list(problem="x", attempted_at=at(9, 46)), at(9, 47), None),
    ],
)
def test_what_is_due(today, now, job):
    assert schedule.scan_due(filters.default_config(), today, now) == job


def test_only_one_job_runs_at_a_time(monkeypatch):
    """The second caller arrives while the first is inside its job."""
    ran = []

    def first(user_id, *, first):
        ran.append(scan.running_job())
        schedule.run_job("recheck", user_id)

    monkeypatch.setattr(scan, "run_scan", first)
    schedule.run_job("scan", USER)
    assert ran == ["scan"]
    assert scan.running_job() is None


def test_nothing_runs_until_the_trader_turns_the_daily_scan_on(monkeypatch):
    jobs = []
    monkeypatch.setattr(schedule, "run_job", lambda job, user: jobs.append((job, user)))
    monkeypatch.setattr(schedule, "now_ist", lambda: NINE_THIRTY)
    schedule.tick()
    assert jobs == []

    store.save_settings(USER, filters.default_config().to_dict(), True, at(9, 0))
    schedule.tick()
    assert jobs == [("load", USER), ("swing", USER), ("scan", USER)]


def test_the_scan_waits_for_the_broker_login_and_starts_with_it(monkeypatch):
    store.save_settings(USER, filters.default_config().to_dict(), True, at(9, 0))
    clock, logged_in, scans = [NINE_THIRTY], [False], []
    monkeypatch.setattr(schedule, "now_ist", lambda: clock[0])
    monkeypatch.setattr(scan, "broker_logged_in", lambda _user: logged_in[0])
    monkeypatch.setattr(
        schedule,
        "run_job",
        lambda job, _user: scans.append(job) if job not in ("load", "swing") else None,
    )
    schedule.tick()
    found = store.get_list(USER, SCAN_DAY)
    assert (scans, found["problem"], found["scanned_at"]) == ([], scan.WAITING, None)

    logged_in[0] = True
    clock[0] = NINE_THIRTY + timedelta(minutes=1)
    schedule.tick()
    assert scans == ["scan"]


@pytest.mark.parametrize(
    ("key", "session", "ready"),
    [
        ("key", (None, None, None, "expired"), False),
        ("key", ("token", "abc", "1", None), True),
        # Without an API key the scan runs, to say that one is missing.
        (None, (None, None, None, "expired"), True),
    ],
)
def test_whether_a_broker_is_there_to_ask(monkeypatch, key, session, ready):
    monkeypatch.setattr("database.auth_db.get_api_key_for_tradingview", lambda _user: key)
    monkeypatch.setattr(
        "services.strategy_module.order_dispatch.resolve_session", lambda _key: session
    )
    assert scan.broker_logged_in(USER) is ready


@pytest.mark.parametrize(
    ("now", "daily", "runs", "held"),
    [
        (NINE_THIRTY, True, [], True),
        (NINE_THIRTY, False, [USER], True),
        (NINE_THIRTY, False, [], False),
        (NINE_THIRTY.replace(hour=8), True, [USER], False),
        (NINE_THIRTY.replace(hour=16), True, [USER], False),
        # A holiday.
        (NINE_THIRTY.replace(day=25), True, [USER], False),
    ],
)
def test_the_computer_is_kept_awake_only_in_market_hours_with_work(
    monkeypatch, now, daily, runs, held
):
    asked = []
    monkeypatch.setattr(schedule.keep_awake, "hold", asked.append)
    monkeypatch.setattr(schedule.trade_desk_db, "users_with_runs", lambda: runs)
    monkeypatch.setattr(schedule, "is_trading_day", lambda day: day == SCAN_DAY)
    schedule._keep_awake(now, daily)
    assert asked == [held]


def test_a_filter_added_in_an_update_takes_its_starting_value():
    raw = filters.default_config().to_dict()
    del raw["filters"]["gap"]
    raw["filters"]["price"]["min"] = 75
    store.save_settings(USER, raw, True, at(9, 0))

    found, enabled = scan.settings_for(USER)

    assert enabled is True
    assert found.number("price", "min") == 75
    assert found.filters["gap"] == {"on": False, "min_pct": 2}


# --- The routes ------------------------------------------------------------


@pytest.fixture
def client(monkeypatch):
    from flask import Flask

    import utils.session
    from blueprints.stock_trading import stock_trading_bp
    from limiter import limiter

    monkeypatch.setattr(utils.session, "is_session_valid", lambda: True)
    app = Flask(__name__)
    app.secret_key = "test"
    limiter.init_app(app)
    app.register_blueprint(stock_trading_bp)
    with app.test_client() as client:
        with client.session_transaction() as session:
            session["user"] = USER
        yield client


def both(day):
    """The settings of both lists, the swing ones with the same filters for every stock."""
    swing = filters.default_config("swing").to_dict()
    for key in filters.SHARED:
        swing["filters"][key] = day["filters"][key]
    return {"stock": day, "swing": swing}


@pytest.mark.parametrize(
    ("key", "value", "field"),
    [
        ("trend", {"on": True, "days": 0, "min_pct": 5}, "swing.trend.days"),
        ("price", {"on": True, "min": 1, "max": 2}, None),
    ],
)
def test_the_swing_settings_are_checked_with_the_others(client, key, value, field):
    configs = both(filters.default_config().to_dict())
    configs["swing"]["filters"][key] = value
    reply = client.put("/stock-trading/api/settings", json={"configs": configs, "enabled": True})
    assert (reply.status_code, reply.get_json()["field"]) == (400, field)
    assert store.get_settings(USER) is store.get_settings(USER, "swing") is None


def test_state_shows_the_starting_filters_and_that_nothing_is_loaded(client):
    data = client.get("/stock-trading/api/state").get_json()["data"]
    assert data["configs"] == both(filters.default_config().to_dict())
    assert data["enabled"] is False
    assert (data["nse"]["ready"], data["nse"]["days"]) == (False, 0)


def test_settings_are_saved_and_read_back(client):
    raw = config(price={"min": 100}).to_dict()
    reply = client.put("/stock-trading/api/settings", json={"configs": both(raw), "enabled": True})
    assert reply.status_code == 200
    data = client.get("/stock-trading/api/state").get_json()["data"]
    assert (data["configs"]["swing"]["filters"]["price"]["min"], data["enabled"]) == (100, True)


@pytest.mark.parametrize("enabled", ["false", 1, None])
def test_the_daily_switch_must_be_true_or_false(client, enabled):
    raw = filters.default_config().to_dict()
    reply = client.put(
        "/stock-trading/api/settings", json={"configs": both(raw), "enabled": enabled}
    )
    assert reply.status_code == 400
    assert store.get_settings(USER) is None


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"price": {"min": -1}}, "price.min"),
        ({"price": {"min": 900, "max": 100}}, "price.min"),
        ({"last_entry_time": "09:25"}, "last_entry_time"),
        ({"recheck_minutes": 1}, "recheck_minutes"),
    ],
)
def test_a_refused_filter_names_its_field(client, changes, field):
    raw = filters.default_config().to_dict()
    for key, value in changes.items():
        if key in raw["filters"]:
            raw["filters"][key].update(value)
        else:
            raw[key] = value
    reply = client.put("/stock-trading/api/settings", json={"configs": both(raw), "enabled": True})
    assert (reply.status_code, reply.get_json()["field"]) == (400, field)


def test_trying_without_nse_data_says_what_to_do(client):
    raw = filters.default_config().to_dict()
    reply = client.post("/stock-trading/api/try", json={"configs": both(raw)})
    assert reply.status_code == 409
    assert "Press Load NSE data" in reply.get_json()["message"]


def test_a_second_start_is_refused_while_one_runs(client, monkeypatch):
    with scan.claim("load"):
        assert client.post("/stock-trading/api/scan").status_code == 409


@pytest.mark.parametrize(("body", "code"), [({"removed": "yes"}, 400), ({"removed": True}, 404)])
def test_changing_a_stock_checks_the_body_and_the_owner(client, body, code):
    assert client.patch("/stock-trading/api/stocks/NONE", json=body).status_code == code
