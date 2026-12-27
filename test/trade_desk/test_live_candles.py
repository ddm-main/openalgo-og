"""Candles built from live prices, and when the broker's are used instead."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pytest
from desk_world import SBIN, USER, Feed, World, plain, start

from database import trade_desk_db as store
from services.stock_filter.clock import IST
from services.trade_desk import live_candles, settings, signals
from services.trade_setups import past_candles
from services.trade_setups.rules import Candles
from services.trade_setups.settings import SetupError

NIFTY = ("NIFTY", "NSE_INDEX")


def at(hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 12, 24, hour, minute, second, tzinfo=IST)


def when(hour: int, minute: int) -> int:
    return int(at(hour, minute).timestamp())


def table(candles: Candles | None) -> list[tuple[float, ...]]:
    assert candles is not None
    return [
        tuple(float(getattr(candles, name)[place]) for name in ("open", "high", "low", "close"))
        + (float(candles.volume[place]),)
        for place in range(len(candles))
    ]


def made(first: tuple[int, int], prices: list[float], volume: float = 100) -> Candles:
    """5-minute candles that stand still at each price."""
    start_at = when(*first)
    each = np.array(prices, dtype=float)
    return Candles(
        time=np.array([start_at + 300 * place for place in range(len(prices))]),
        open=each,
        high=each,
        low=each,
        close=each,
        volume=np.full(len(prices), float(volume)),
        minutes=5,
    )


@pytest.fixture
def feed(world: World) -> Feed:
    made_up = Feed(world)
    world.now = at(9, 58)
    made_up.live.follow([SBIN, NIFTY], "key")
    return made_up


def tell(feed: Feed, moment: datetime, price: float, volume: float | None, **extra: Any) -> None:
    feed.world.now = moment
    feed.say("SBIN", price, volume, **extra)


def busy(feed: Feed, first: datetime, last: datetime) -> None:
    """Prices of another stock, so the feed is never quiet."""
    moment = first
    while moment <= last:
        feed.world.now = moment
        feed.say("NIFTY", 25_000, None, "NSE_INDEX")
        moment += timedelta(seconds=5)


def test_a_candle_holds_the_first_highest_lowest_and_last_price_and_its_own_volume(feed):
    tell(feed, at(9, 59, 58), 100, 5_000)
    for second, price, volume in ((1, 101, 5_010), (9, 104, 5_050), (17, 99, 5_060), (25, 102, 0)):
        tell(feed, at(10, 0, second), price, volume or 5_100)
    tell(feed, at(10, 0, 34), 102, 5_100)
    tell(feed, at(10, 0, 43), 102, 5_100)
    tell(feed, at(10, 0, 52), 103, 5_130)
    built = feed.live.candles(SBIN, 1, when(10, 0), when(10, 1))
    assert table(built) == [(101, 104, 99, 103, 130)]


def test_minutes_are_joined_into_the_candle_a_setup_reads(feed):
    tell(feed, at(9, 59, 58), 100, 1_000)
    for minute, price in enumerate((101, 105, 98, 102, 103)):
        busy(feed, at(10, minute, 1), at(10, minute, 56))
        tell(feed, at(10, minute, 57), price, 1_000 + 10 * (minute + 1))
    built = feed.live.candles(SBIN, 5, when(10, 0), when(10, 5))
    assert table(built) == [(101, 105, 98, 103, 50)]


def test_a_trade_told_late_belongs_to_the_minute_it_was_made_in(feed):
    tell(feed, at(9, 59, 58), 100, 1_000)
    tell(feed, at(10, 0, 5), 101, 1_010)
    busy(feed, at(10, 0, 10), at(10, 0, 55))
    tell(feed, at(10, 1, 1), 109, 1_020, ltt=(when(10, 0) + 59) * 1000)
    # Some brokers send the time in seconds.
    tell(feed, at(10, 1, 2), 90, 1_030, ltt=when(10, 0) + 59)
    tell(feed, at(10, 1, 3), 200, 1_040, ltt=when(10, 1) + 2)
    built = feed.live.candles(SBIN, 1, when(10, 0), when(10, 1))
    assert table(built) == [(101, 109, 90, 90, 30)]


def test_an_index_has_candles_without_volume(feed):
    busy(feed, at(9, 59, 55), at(10, 0, 58))
    built = feed.live.candles(NIFTY, 1, when(10, 0), when(10, 1))
    assert table(built) == [(25_000, 25_000, 25_000, 25_000, 0)]


def test_a_quiet_feed_starts_the_count_again(feed):
    tell(feed, at(9, 59, 58), 100, 1_000)
    tell(feed, at(10, 0, 5), 101, 1_010)
    # Eleven seconds without any price at all.
    busy(feed, at(10, 0, 16), at(10, 0, 56))
    tell(feed, at(10, 0, 58), 102, 1_020)
    assert feed.live.candles(SBIN, 1, when(10, 0), when(10, 1)) is None
    busy(feed, at(10, 1, 1), at(10, 1, 56))
    tell(feed, at(10, 1, 58), 103, 1_050)
    assert table(feed.live.candles(SBIN, 1, when(10, 1), when(10, 2))) == [(103,) * 4 + (30,)]


def test_volume_is_not_counted_across_a_gap(feed):
    tell(feed, at(9, 59, 58), 100, 1_000)
    busy(feed, at(10, 0, 30), at(10, 1, 0))
    tell(feed, at(10, 1, 5), 101, 1_500)
    busy(feed, at(10, 1, 10), at(10, 1, 55))
    assert feed.live.candles(SBIN, 1, when(10, 1), when(10, 2)) is None


def test_a_candle_that_had_begun_before_it_was_heard_is_not_used(world):
    feed = Feed(world)
    world.now = at(10, 0, 20)
    feed.live.follow([NIFTY], "key")
    busy(feed, at(10, 0, 25), at(10, 1, 55))
    assert feed.live.candles(NIFTY, 1, when(10, 0), when(10, 1)) is None
    assert feed.live.candles(NIFTY, 1, when(10, 1), when(10, 2)) is not None


def test_a_feed_that_stopped_before_the_close_gives_no_candle(feed):
    tell(feed, at(9, 59, 58), 100, 1_000)
    busy(feed, at(10, 0, 1), at(10, 0, 46))
    tell(feed, at(10, 0, 49), 101, 1_010)
    assert feed.live.candles(SBIN, 1, when(10, 0), when(10, 1)) is None


def test_a_new_connection_is_asked_again_and_counts_from_there(feed):
    tell(feed, at(9, 59, 58), 100, 1_000)
    tell(feed, at(10, 0, 2), 101, 1_010)
    feed.sign_in()
    feed.live.follow([SBIN, NIFTY], "key")
    assert feed.heard == {SBIN, NIFTY}
    busy(feed, at(10, 0, 5), at(10, 0, 55))
    tell(feed, at(10, 0, 58), 102, 1_020)
    assert feed.live.candles(SBIN, 1, when(10, 0), when(10, 1)) is None


def test_without_the_volume_before_it_a_share_has_no_candle(feed):
    busy(feed, at(9, 59, 50), at(10, 0, 50))
    tell(feed, at(10, 0, 55), 101, 1_010)
    assert feed.live.candles(SBIN, 1, when(10, 0), when(10, 1)) is None


@pytest.mark.parametrize("price", [None, 0, -5, "101", True, float("nan"), float("inf")])
def test_a_price_that_is_not_a_price_is_left_out(feed, price):
    tell(feed, at(9, 59, 58), 100, 1_000)
    tell(feed, at(10, 0, 5), 101, 1_010)
    busy(feed, at(10, 0, 10), at(10, 0, 50))
    tell(feed, at(10, 0, 55), price, 1_010)
    assert table(feed.live.candles(SBIN, 1, when(10, 0), when(10, 1))) == [(101,) * 4 + (10,)]


def test_a_feed_that_cannot_be_reached_is_left_alone_for_a_minute(world):
    asked = []

    def connect(_key: str) -> live_candles.Client:
        asked.append(world.now)
        raise ConnectionError

    live = live_candles.LiveCandles(connect, lambda: world.now.timestamp())
    for second in (0, 15, 59, 60):
        world.now = at(10, 0) + timedelta(seconds=second)
        live.follow([SBIN], "key")
    assert asked == [at(10, 0), at(10, 1)]


def test_a_refused_stock_is_asked_for_again_after_a_minute(world):
    feed = Feed(world)
    feed.refuse = {"SBIN"}
    feed.live.follow([SBIN, NIFTY], "key")
    assert feed.heard == {NIFTY}
    feed.refuse = set()
    feed.live.follow([SBIN, NIFTY], "key")
    assert feed.heard == {NIFTY}
    world.now += timedelta(seconds=60)
    feed.live.follow([SBIN, NIFTY], "key")
    assert feed.heard == {SBIN, NIFTY}


def test_only_another_days_stocks_are_let_go(feed):
    feed.live.follow([NIFTY], "key")
    assert feed.heard == {SBIN, NIFTY}
    feed.world.now += timedelta(days=1)
    feed.live.follow([NIFTY], "key")
    assert feed.heard == {NIFTY}


# --- Adding live candles to the broker's ---------------------------------------------------


def live_until(feed: Feed, first: tuple[int, int], price: float, volume: float = 100) -> None:
    """Five minutes at one price, after a trade that gives the volume before them."""
    begins = at(*first)
    tell(feed, begins - timedelta(seconds=2), price, 1_000)
    busy(feed, begins, begins + timedelta(seconds=290))
    tell(feed, begins + timedelta(seconds=295), price, 1_000 + volume)


def test_live_candles_follow_the_brokers(feed):
    feed.newest.keep(SBIN, 5, made((9, 50), [100, 101]))
    live_until(feed, (10, 0), 102)
    joined = feed.newest.read(SBIN, 5, when(10, 5) + 4)
    assert joined is not None
    assert list(joined.close) == [100, 101, 102]
    assert list(joined.time) == [when(9, 50), when(9, 55), when(10, 0)]


def test_a_stock_that_did_not_trade_is_asked_for(feed):
    feed.newest.keep(SBIN, 5, made((9, 50), [100, 101]))
    tell(feed, at(9, 59, 58), 101, 1_000)
    busy(feed, at(10, 0), at(10, 4, 58))
    assert feed.newest.read(SBIN, 5, when(10, 5) + 4) is None


def test_yesterdays_candles_are_not_added_to(feed):
    feed.newest.keep(SBIN, 5, made((9, 50), [100, 101]))
    assert feed.newest.read(SBIN, 5, when(10, 0) + 4) is not None
    assert feed.newest.read(SBIN, 5, when(10, 0) + 86_400) is None
    feed.newest.forget_before(live_candles.day_of(when(10, 0) + 86_400))
    assert not feed.newest._seeds


@pytest.mark.parametrize(
    ("broker", "volume", "trusted"),
    [(102, 100, True), (102.15, 109, True), (102.4, 100, False), (102, 125, False)],
)
def test_live_candles_far_from_the_brokers_are_not_used_again_that_day(
    feed, broker, volume, trusted
):
    feed.newest.keep(SBIN, 5, made((9, 50), [100, 101]))
    live_until(feed, (10, 0), 102)
    assert feed.newest.read(SBIN, 5, when(10, 5) + 4) is not None
    assert feed.newest.unchecked(4) == [(SBIN, 5)]
    feed.newest.check(SBIN, 5, made((9, 50), [100, 101, broker], volume))
    assert feed.newest.unchecked(4) == []
    held = feed.newest.read(SBIN, 5, when(10, 5) + 19)
    assert (held is not None) is trusted
    if held is not None:
        assert held.close[-1] == broker


def test_a_candle_the_broker_has_not_sent_yet_is_not_a_difference(feed):
    feed.newest.keep(SBIN, 5, made((9, 50), [100, 101]))
    live_until(feed, (10, 0), 102)
    feed.newest.read(SBIN, 5, when(10, 5) + 4)
    feed.newest.check(SBIN, 5, made((9, 50), [100, 101]))
    assert feed.newest.read(SBIN, 5, when(10, 5) + 19) is not None


def test_a_candle_the_broker_never_had_is_a_difference():
    built = made((10, 0), [102, 102])
    broker = made((10, 0), [102, 102, 102])
    assert not live_candles.differs(built, broker)
    assert live_candles.differs(built, past_candles._take(broker, broker.time != when(10, 0)))


# --- In the running setups ------------------------------------------------------------------


@pytest.fixture
def desk_feed(world: World, monkeypatch: pytest.MonkeyPatch) -> tuple[Feed, list[datetime]]:
    """A running setup on SBIN whose broker gives a flat day, and the times it was asked."""
    feed = Feed(world)
    asked: list[datetime] = []

    def ask(self: Any, _instrument: Any, _minutes: int) -> Candles:
        asked.append(world.now)
        closed = (self.closed_by - when(9, 15)) // 300
        return made((9, 15), [100.0] * closed)

    monkeypatch.setattr(live_candles, "newest", feed.newest)
    monkeypatch.setattr(signals._Candles, "ask", ask)
    monkeypatch.setattr(signals.scan, "api_key_for", lambda _user: "key")
    setup = plain()
    setup["entry"]["symbols"] = "SBIN"
    start(world, setup)
    return feed, asked


def busy_sbin(feed: Feed, first: datetime, last: datetime) -> None:
    """SBIN at 100, traded without a break and for 100 shares in all."""
    moment = first
    while moment < last:
        tell(feed, moment, 100, 1_000)
        moment += timedelta(seconds=5)
    tell(feed, last, 100, 1_100)


def pass_at(world: World, moment: datetime) -> None:
    world.now = moment
    signals.look(USER, moment)


def test_the_broker_is_asked_once_and_then_only_to_check(world, desk_feed):
    feed, asked = desk_feed
    pass_at(world, at(9, 58, 4))
    assert feed.heard == {SBIN}
    assert asked == []
    pass_at(world, at(10, 0, 4))
    assert asked == [at(10, 0, 4)]
    busy_sbin(feed, at(9, 59, 58), at(10, 4, 58))
    signals.found.clear()
    pass_at(world, at(10, 5, 4))
    assert len(signals.found) == 1
    assert asked == [at(10, 0, 4)]
    pass_at(world, at(10, 5, 19))
    assert asked == [at(10, 0, 4), at(10, 5, 19)]
    pass_at(world, at(10, 5, 34))
    assert len(asked) == 2


def test_a_candle_the_broker_sends_late_is_taken_from_live_prices(world, desk_feed, monkeypatch):
    feed, asked = desk_feed
    pass_at(world, at(9, 54, 4))
    busy_sbin(feed, at(9, 54, 10), at(9, 59, 58))
    late = made((9, 15), [100.0] * 8)
    monkeypatch.setattr(signals._Candles, "ask", lambda *_args: asked.append(world.now) or late)
    pass_at(world, at(10, 0, 4))
    assert not signals.found
    pass_at(world, at(10, 0, 19))
    assert len(signals.found) == 1
    assert asked == [at(10, 0, 4)]


def test_switched_off_no_live_price_is_asked_for(world, desk_feed):
    feed, asked = desk_feed
    store.save_settings(USER, {"live_candles": False})
    pass_at(world, at(9, 58, 4))
    pass_at(world, at(10, 0, 4))
    pass_at(world, at(10, 5, 4))
    assert feed.heard == set()
    assert asked == [at(10, 0, 4), at(10, 5, 4)]


def test_the_switch_must_be_on_or_off():
    with pytest.raises(SetupError, match="on or off"):
        settings.parse({**settings.START, "live_candles": "yes"})
    assert settings.parse(dict(settings.START))["live_candles"] is True
