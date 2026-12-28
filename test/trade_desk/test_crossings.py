"""Running setups that open as soon as a level is crossed, and what keeps a signal from trading."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pytest
from desk_world import USER, World, plain, start, trades

from database import trade_desk_db as store
from services.risk import Side
from services.stock_filter import price_bands
from services.stock_filter.clock import IST
from services.trade_desk import checks, settings, signals
from services.trade_desk.signals import Cross
from services.trade_setups import past_candles, reasons
from services.trade_setups.settings import SetupError, starting_setup

BUY, SELL = Side.BUY, Side.SELL
LEVELS = (Cross(BUY, 101.0, "crossed up"), Cross(SELL, 99.0, "crossed down"))
TODAY = date(2026, 12, 24)


def waiting(world: World, setup: dict[str, Any] | None = None) -> int:
    """A setup waiting for 101 or 99, with the price at 100."""
    run_id = start(world, plain() if setup is None else setup)
    world.signal(run_id, None, 100, crosses=LEVELS)
    world.step()
    assert not trades()
    return run_id


@pytest.mark.parametrize(("price", "action", "why"), [(101.1, "BUY", "up"), (98.9, "SELL", "down")])
def test_a_trade_opens_as_the_price_crosses(world, price, action, why):
    waiting(world)
    world.price(price)
    world.step()
    world.step()
    assert world.sent() == [(action, 100)]
    assert trades()[0]["state"]["why"] == f"crossed {why}"


def test_touching_the_level_is_not_crossing_it(world):
    waiting(world)
    world.price(101)
    world.step()
    assert not world.sent()


def test_a_level_is_taken_once(world):
    waiting(world)
    world.price(101.1)
    world.step()
    world.step()
    world.price(98)
    for _ in range(4):
        world.step()
    assert len(trades()) == 1 and trades()[0]["status"] == "closed"


def test_a_level_ends_with_its_candle(world):
    waiting(world)
    # The next candle is late: the level holds 40 seconds longer, and no more.
    world.step(5 * 60 + 41)
    world.price(101.1)
    world.step()
    assert not world.sent()


def test_a_newer_candle_replaces_the_level(world):
    run_id = waiting(world)
    world.signal(run_id, None, 100, crosses=(Cross(BUY, 102.0, "higher"),))
    world.price(101.5)
    world.step()
    assert not world.sent()
    world.price(102.1)
    world.step()
    assert world.sent() == [("BUY", 100)]


def test_a_stopped_setup_takes_no_crossing(world):
    run_id = waiting(world)
    assert store.ask_stop(USER, run_id)
    world.price(101.1)
    world.step()
    world.step()
    assert not world.sent()


@pytest.mark.parametrize(("close", "reason"), [(False, ""), (True, "day_limit")])
def test_all_setups_together_close_their_trades_only_when_asked(world, close, reason):
    run_id = start(world, plain())
    config = {**settings.START, "total_loss": 40, "total_close": close}
    settings.save(USER, config, world.now.date())
    world.signal(run_id, BUY, 100)
    world.step()
    world.step()
    world.price(99.5)
    for _ in range(3):
        world.step()
    run = store.get_run(run_id)
    assert run is not None and run["state"]["ended"] == "total"
    assert trades()[0]["exit_reason"] == reason


# --- Read from candles -----------------------------------------------------------------


@pytest.fixture
def broken_out(world: World, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """An opening range of 99 to 101 today, then a candle that closed at 102."""
    found: dict[str, Any] = {"after": [102.0], "bands": {"SBIN": 20.0}}

    def ask(self: Any, _instrument: Any, minutes: int) -> Any:
        rows = []
        for day, prices in (
            (date(2026, 12, 23), [100.0] * 75),
            (TODAY, [100.0] * 3 + found["after"]),
        ):
            opens = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
            for at, price in enumerate(prices):
                when = opens + timedelta(minutes=at * minutes)
                wide = 1.0 if at < 3 else 0.0  # noqa: PLR2004 - the opening range's candles
                rows.append(
                    {
                        "timestamp": int(when.timestamp()),
                        "open": price,
                        "high": price + wide,
                        "low": price - wide,
                        "close": price,
                        "volume": 100,
                    }
                )
        return past_candles.clean(rows, minutes)

    monkeypatch.setattr(signals._Candles, "ask", ask)
    monkeypatch.setattr(signals.scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(price_bands, "current", lambda: found["bands"])
    monkeypatch.setattr(settings, "load", lambda _user: {**settings.START, "live_candles": False})
    return found


def opening_range(**entry: Any) -> dict[str, Any]:
    setup = plain()
    setup["entry"] = starting_setup("opening_range")["entry"]
    setup["entry"].update(
        {
            "stocks": "chosen",
            "symbols": "SBIN",
            "confirmations": [],
            "most_run_pct": 0,
            "near_limit_pct": 1,
            "spread_pct": 0,
            **entry,
        }
    )
    return setup


def look(minute: int = 35) -> signals.Reading:
    signals.found.clear()
    signals.look(USER, datetime(2026, 12, 24, 9, minute, 4, tzinfo=IST))
    ((reading,),) = signals.found
    return reading


@pytest.mark.parametrize(
    ("bands", "side", "words"),
    [
        ({"SBIN": 20.0}, BUY, ""),
        ({"SBIN": 2.0}, None, "SBIN not traded"),
        ({}, None, "SBIN not traded"),
    ],
)
def test_a_signal_near_its_price_limit_is_not_traded_and_said(
    world, broken_out, bands, side, words
):
    run_id = start(world, opening_range())
    broken_out["bands"] = bands
    assert look().side is side
    run = store.get_run(run_id)
    assert run is not None and words in run["note"]


def test_a_quiet_candle_leaves_both_levels_to_be_crossed(world, broken_out):
    start(world, opening_range(when="cross"))
    broken_out["after"] = [100.0]
    reading = look()
    assert reading.side is None
    assert [(cross.side, cross.level) for cross in reading.crosses] == [(BUY, 101), (SELL, 99)]


def test_a_setup_that_waits_for_the_close_has_no_levels(world, broken_out):
    start(world, opening_range())
    broken_out["after"] = [100.0]
    assert look().crosses == ()


def test_a_level_near_the_price_limit_is_not_waited_for(world, broken_out):
    start(world, opening_range(when="cross"))
    broken_out.update(after=[100.0], bands={"SBIN": 2.0})
    # 102 is the most today, so 101 is within one percent of it. 99 is just further from 98.
    assert [cross.level for cross in look().crosses] == [99]


# --- The settings and the ready check --------------------------------------------------


def test_one_live_switch_saved_before_counts_for_both(world):
    store.save_settings(USER, {"live_on": True})
    loaded = settings.load(USER)
    assert (loaded["live_stock"], loaded["live_option"]) == (True, True)
    assert "live_on" not in loaded


def test_live_for_stocks_does_not_allow_options(world):
    config = {**settings.START, "live_stock": True}
    assert settings.live_allowed(config, "stock") and settings.live_allowed(config, "swing")
    assert not settings.live_allowed(config, "option")


@pytest.mark.parametrize("name", ["live_stock", "live_option", "total_close"])
def test_a_switch_takes_only_on_or_off(world, name):
    with pytest.raises(SetupError):
        settings.parse({**settings.START, name: 1})


@pytest.mark.parametrize(
    ("free", "used", "ok"), [(200_000, 0, True), (150_000, 50_000, True), (199_000, 0, False)]
)
def test_the_sandbox_should_hold_the_money_of_both_sections(world, monkeypatch, free, used, ok):
    money = {"data": {"availablecash": str(free), "utiliseddebits": str(used)}}
    monkeypatch.setattr(
        "services.sandbox_service.sandbox_get_funds", lambda *_args: (True, money, 200)
    )
    asked = checks.Asked(USER, "stock", 1, plain(), "sandbox", world.now, "key")
    check = checks._both_sections(asked)
    assert (check.ok, check.needed) == (ok, False)


def test_the_check_names_the_next_trading_day(world, monkeypatch):
    asked = checks.Asked(
        USER, "stock", 1, plain(), "sandbox", datetime(2026, 12, 26, 11, 0, tzinfo=IST), "key"
    )
    assert "28" in checks._day(asked).words


# --- A signal that came before the stock was watched ------------------------------------


def test_a_running_setup_says_when_a_signal_came_earlier(world, broken_out):
    run_id = start(world, opening_range())
    broken_out["after"] = [102.0, 102.0]
    assert look(40).side is None
    run = store.get_run(run_id)
    assert run is not None and run["note"] == (
        "SBIN: the signal came earlier, so a trade needs a new one."
    )


def test_a_setup_started_after_a_breakout_can_still_take_it_once(world, broken_out):
    world.now = datetime(2026, 12, 24, 9, 36, tzinfo=IST)
    start(world, opening_range(late=True))
    broken_out["after"] = [102.0, 102.0]
    reading = look(40)
    assert (reading.side, reading.why) == (BUY, reasons.LATE)
    broken_out["after"] = [102.0, 102.0, 102.0]
    assert look(45).side is None


def test_a_stock_listed_after_its_breakout_can_still_be_taken(world, broken_out, monkeypatch):
    world.now = datetime(2026, 12, 24, 9, 20, tzinfo=IST)
    start(world, opening_range(late=True, stocks="filters", symbols=""))
    joined = datetime(2026, 12, 24, 9, 36, 20)
    row = {"symbol": "SBIN", "side": "buy", "removed": False, "joined_at": joined}
    monkeypatch.setattr(signals.stock_filter_db, "get_list", lambda *_args: {"stocks": [row]})
    broken_out["after"] = [102.0, 102.0]
    reading = look(40)
    assert (reading.side, reading.why) == (BUY, reasons.LATE)
    row["side"] = "sell"
    signals._read.clear()
    assert look(40).side is None
