"""Builds the newest candles from live prices, so every watched stock is read as its candle closes.

A broker gives about one stock's candles a second, so the last of 30 stocks was
read half a minute late. Here the broker's candles are read once, and the ones
after them are built from the live price feed. The broker's own candles are read
again later to check them, and a stock whose candles differ goes back to the
broker's for the day.

A built candle is used only when the feed was heard all through it. A broken
connection, a quiet feed or a late subscription each start the count again.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np

from services.trade_desk.market import Instrument
from services.trade_setups.past_candles import join
from services.trade_setups.rules import Candles
from utils.logging import get_logger

logger = get_logger(__name__)

#: Quote mode, because candles need the day's volume and not only the price.
_MODE = "Quote"
#: A feed with several stocks is never this quiet while the market is open.
QUIET_SECONDS = 10
#: How long a feed that could not be reached is left alone.
_RETRY_SECONDS = 60
#: How far a built candle may be from the broker's, in percent.
PRICE_PCT = 0.2
VOLUME_PCT = 10.0
_DAY = 86_400
#: Above this a time is in milliseconds; in seconds it would be the year 5138.
_MILLIS = 1e11
_IST_OFFSET = 19_800


class Client(Protocol):
    """The part of the shared websocket client used here."""

    callbacks: dict[str, list[Callable[[dict[str, Any]], None]]]

    def register_callback(
        self, event_type: str, callback: Callable[[dict[str, Any]], None]
    ) -> None: ...

    def subscribe(self, symbols: list[dict[str, str]], mode: str) -> dict[str, Any]: ...

    def unsubscribe(self, symbols: list[dict[str, str]], mode: str) -> dict[str, Any]: ...


@dataclass(slots=True)
class _Minute:
    open: float
    high: float
    low: float
    close: float
    #: The day's volume at the last trade of the minute; None when it was not sent.
    volume: float | None


@dataclass(slots=True)
class _Stock:
    #: Heard without a break since then.
    since: float
    minutes: dict[int, _Minute] = field(default_factory=dict)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if 0 < value < float("inf") else None


def day_of(moment: float) -> int:
    return int(moment + _IST_OFFSET) // _DAY


def _client(api_key: str) -> Client:
    from services.websocket_client import get_websocket_client

    return get_websocket_client(api_key)


class LiveCandles:
    """One-minute candles of the stocks being watched, from the shared price feed.

    ``heard`` runs on the feed's thread and the rest on the scheduler's. The lock
    guards memory only and is never held over the network.
    """

    def __init__(
        self,
        connect: Callable[[str], Client] = _client,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._connect = connect
        self._clock = clock
        self._lock = threading.Lock()
        self._stocks: dict[Instrument, _Stock] = {}
        self._last_heard = 0.0
        self._retry_at = 0.0

    # --- The feed ---

    def follow(self, wanted: Iterable[Instrument], api_key: str) -> None:
        """Hear these stocks from now on. Does nothing for the ones already heard."""
        now = self._clock()
        if now < self._retry_at:
            return
        wanted = set(wanted)
        try:
            client = self._connect(api_key)
        except ConnectionError as error:
            logger.info("Candles come from the broker while live prices are away: %s", error)
            self._retry_at = now + _RETRY_SECONDS
            return
        for event, callback in (("market_data", self.heard), ("auth", self._signed_in)):
            if callback not in client.callbacks.get(event, ()):
                client.register_callback(event, callback)
        with self._lock:
            new = sorted(wanted - set(self._stocks))
            # Another day's stocks are dropped; one dropped from today's list may come back.
            old = sorted(
                key
                for key, stock in self._stocks.items()
                if key not in wanted and day_of(stock.since) != day_of(now)
            )
            for key in old:
                del self._stocks[key]
        if old:
            client.unsubscribe(_rows(old), mode=_MODE)
        if new:
            self._subscribe(client, new)

    def _subscribe(self, client: Client, new: list[Instrument]) -> None:
        reply = client.subscribe(_rows(new), mode=_MODE)
        accepted = {
            (row.get("symbol"), row.get("exchange"))
            for row in reply.get("subscriptions") or []
            if row.get("status") == "success"
        }
        now = self._clock()
        with self._lock:
            for key in new:
                if key in accepted:
                    self._stocks[key] = _Stock(since=now)
        if len(accepted) < len(new):
            self._retry_at = now + _RETRY_SECONDS
            logger.info("Live prices were refused for %d stocks", len(new) - len(accepted))

    def _signed_in(self, _reply: dict[str, Any]) -> None:
        """A new connection carries no subscriptions, so everything is asked for again."""
        with self._lock:
            self._stocks.clear()

    def heard(self, message: dict[str, Any]) -> None:
        """Take one price from the feed."""
        symbol, exchange = message.get("symbol"), message.get("exchange")
        if not isinstance(symbol, str) or not isinstance(exchange, str):
            return
        nested = message.get("data")
        data: Mapping[str, Any] = nested if isinstance(nested, Mapping) else message
        now = self._clock()
        with self._lock:
            if now - self._last_heard > QUIET_SECONDS:
                for each in self._stocks.values():
                    each.since = now
                    # Trades in the gap were not heard, so volume cannot be counted across it.
                    each.minutes.clear()
            self._last_heard = now
            stock = self._stocks.get((symbol, exchange))
            price = _number(data.get("ltp"))
            if stock is None or price is None:
                return
            # The exchange's own time of the trade, so one told late is still in its minute.
            traded = _number(data.get("ltt"))
            moment = now if traded is None else traded / 1000 if traded > _MILLIS else traded
            if moment < stock.since or moment > now + QUIET_SECONDS:
                return
            _put(stock.minutes, int(moment) // 60 * 60, price, _number(data.get("volume")))

    # --- The candles ---

    def candles(
        self, instrument: Instrument, minutes: int, start: int, closed_by: int
    ) -> Candles | None:
        """The candles from one moment to another, or None unless all of them were heard.

        Args:
            instrument: Its symbol and exchange.
            minutes: The candle size.
            start: When the first candle starts.
            closed_by: When the last one has closed.
        """
        with self._lock:
            stock = self._stocks.get(instrument)
            if stock is None or stock.since > start:
                return None
            if self._last_heard < closed_by - QUIET_SECONDS:
                return None
            found = {
                at: (one.open, one.high, one.low, one.close, one.volume)
                for at, one in stock.minutes.items()
                if at < closed_by
            }
        index = instrument[1].endswith("_INDEX")
        return _grouped(found, minutes * 60, start, closed_by, index)


def _rows(keys: Iterable[Instrument]) -> list[dict[str, str]]:
    return [{"symbol": symbol, "exchange": exchange} for symbol, exchange in keys]


def _put(minutes: dict[int, _Minute], at: int, price: float, volume: float | None) -> None:
    one = minutes.get(at)
    if one is None:
        minutes[at] = _Minute(price, price, price, price, volume)
        return
    one.high, one.low, one.close = max(one.high, price), min(one.low, price), price
    if volume is not None:
        one.volume = volume if one.volume is None else max(volume, one.volume)


def _grouped(
    found: Mapping[int, tuple[float, float, float, float, float | None]],
    size: int,
    start: int,
    closed_by: int,
    index: bool,
) -> Candles | None:
    """Minutes joined into candles. None when a volume cannot be worked out."""
    earlier = [at for at in found if at < start]
    # An index has no volume. For a share, a candle's is the day's volume less what came before.
    total = found[max(earlier)][4] if earlier else None
    rows: list[tuple[float, ...]] = []
    for opens in range(start, closed_by, size):
        inside = [found[at] for at in range(opens, opens + size, 60) if at in found]
        if not inside:
            continue
        volume = 0.0
        if not index:
            last = inside[-1][4]
            if total is None or last is None:
                return None
            volume, total = max(0.0, last - total), last
        rows.append(
            (
                opens,
                inside[0][0],
                max(row[1] for row in inside),
                min(row[2] for row in inside),
                inside[-1][3],
                volume,
            )
        )
    table = np.array(rows, dtype=float).reshape(-1, 6)
    return Candles(
        time=table[:, 0].astype(np.int64),
        open=table[:, 1],
        high=table[:, 2],
        low=table[:, 3],
        close=table[:, 4],
        volume=table[:, 5],
        minutes=size // 60,
    )


def differs(built: Candles, broker: Candles) -> bool:
    """Whether candles built here are far from the broker's over the time both cover."""
    at = {int(moment): place for place, moment in enumerate(broker.time)}
    mine_total = broker_total = 0.0
    for place, moment in enumerate(built.time):
        if not len(broker) or moment > broker.time[-1]:
            break
        other = at.get(int(moment))
        if other is None:
            return True
        for name in ("high", "low", "close"):
            mine, theirs = float(getattr(built, name)[place]), float(getattr(broker, name)[other])
            if abs(mine / theirs - 1) * 100 > PRICE_PCT:
                return True
        mine_total += float(built.volume[place])
        broker_total += float(broker.volume[other])
    # Together, because a trade at the turn of a minute may be counted on either side of it.
    return broker_total > 0 and abs(mine_total / broker_total - 1) * 100 > VOLUME_PCT


@dataclass(slots=True)
class _Seed:
    """The broker's candles of one stock, which live ones are added to."""

    candles: Candles
    #: When the last of them closed.
    until: int
    #: The live candles added since, not yet checked.
    built: Candles | None = None


class Newest:
    """Each stock's candles up to now: the broker's, then live ones until the broker's are read again.

    Used by the one scheduler job that reads signals, so it needs no lock. Only ``look`` is
    called from elsewhere, and it writes nothing.
    """

    def __init__(self, feed: LiveCandles) -> None:
        self.feed = feed
        self._seeds: dict[tuple[Instrument, int], _Seed] = {}
        #: Stocks whose live candles were wrong, with the day.
        self._distrusted: dict[Instrument, int] = {}

    def keep(self, instrument: Instrument, minutes: int, candles: Candles) -> None:
        """Remember the broker's candles, to add live ones to."""
        until = int(candles.time[-1]) + minutes * 60
        self._seeds[instrument, minutes] = _Seed(candles, until)

    def read(self, instrument: Instrument, minutes: int, closed_by: int) -> Candles | None:
        """The candles up to a moment, or None when the broker has to be asked."""
        seed = self._seeds.get((instrument, minutes))
        today = day_of(closed_by)
        if seed is None or self._distrusted.get(instrument) == today:
            return None
        size = minutes * 60
        end = seed.until + (closed_by - seed.until) // size * size
        if end <= seed.until:
            return seed.candles
        built = self.feed.candles(instrument, minutes, seed.until, end)
        # A stock that did not trade is asked for too, to be sure it was not missed here.
        if built is None or not len(built) or int(built.time[-1]) != end - size:
            return None
        seed.built = built
        return join(seed.candles, built)

    def look(self, instrument: Instrument, minutes: int, closed_by: int) -> Candles | None:
        """The candles up to a moment for a page to show, or None when they are not all here.

        Unlike ``read`` it changes nothing, so any thread may call it.
        """
        seed = self._seeds.get((instrument, minutes))
        if seed is None or self._distrusted.get(instrument) == day_of(closed_by):
            return None
        size = minutes * 60
        end = seed.until + (closed_by - seed.until) // size * size
        if end <= seed.until:
            return seed.candles
        built = self.feed.candles(instrument, minutes, seed.until, end)
        return None if built is None else join(seed.candles, built)

    def unchecked(self, most: int) -> list[tuple[Instrument, int]]:
        """Stocks with live candles nobody has checked, the longest waiting first."""
        waiting = [(seed.until, key) for key, seed in self._seeds.items() if seed.built is not None]
        return [key for _until, key in sorted(waiting)[:most]]

    def check(self, instrument: Instrument, minutes: int, broker: Candles) -> None:
        """Compare what was built with the broker's own candles, and go on from those."""
        seed = self._seeds[instrument, minutes]
        if seed.built is not None and differs(seed.built, broker):
            self._distrusted[instrument] = day_of(int(seed.built.time[-1]))
            logger.warning(
                "Live candles of %s differ from the broker's, which are used for the day",
                instrument[0],
            )
        if len(broker) and int(broker.time[-1]) + minutes * 60 > seed.until:
            self.keep(instrument, minutes, broker)
        else:
            seed.built = None

    def forget_before(self, day: int) -> None:
        """Drop other days' candles."""
        for key in [key for key, seed in self._seeds.items() if day_of(seed.until - 1) < day]:
            del self._seeds[key]
        for stock in [stock for stock, when in self._distrusted.items() if when < day]:
            del self._distrusted[stock]


#: The one builder of this process.
newest = Newest(LiveCandles())
