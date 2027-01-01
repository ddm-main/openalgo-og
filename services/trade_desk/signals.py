"""Reads candles once they close and says what each running setup wants to do.

It only reads. What it finds goes into ``found``, which the desk empties on its
next pass, so orders are sent from one place.
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from database import stock_filter_db, trade_setups_db
from database import trade_desk_db as store
from services.risk import Side
from services.stock_filter import price_bands, scan
from services.stock_filter.clock import now_ist, stored
from services.trade_desk import live_candles, market, settings
from services.trade_desk.contracts import INDEXES
from services.trade_desk.market import Instrument
from services.trade_setups import past_candles, reasons, simulate
from services.trade_setups.keeping import is_kept
from services.trade_setups.manage import STOP_EXITS, Levels
from services.trade_setups.rules import MARKET_OPEN, Candles
from services.trade_setups.settings import (
    CANDLE_MINUTES,
    SetupError,
    complete,
    minutes_of,
    parse_setup,
    split_symbols,
)
from utils.db_sessions import remove_all_scoped_sessions
from utils.logging import get_logger
from utils.trading_calendar import is_trading_day, prev_trading_day

logger = get_logger(__name__)

#: Stocks one setup can watch. A broker gives about one stock's candles a second.
MOST_WATCHED = 30
#: Calendar days of candles read before today, as in a past test.
_WARM_UP_DAYS = 50
_SWING_WARM_UP_DAYS = 300
#: How a run's note begins while something keeps it from trading.
NOT_TRADING = "Not trading: "
#: Minutes a swing setup may still be read after its time.
_SWING_LATE = 30
#: Stocks checked against the broker in a pass with nothing to read, about a second each.
_CHECKS = 4
MARKET_CLOSE = 15 * 60 + 30
#: Stocks named in a note before the rest are only counted.
_MOST_NAMED = 5


@dataclass(frozen=True, slots=True)
class Cross:
    """A level that opens a trade as soon as the price passes it, until the next candle is read."""

    side: Side
    level: float
    why: str
    score: float | None = None


@dataclass(frozen=True, slots=True)
class Reading:
    """What one closed candle says for one setup and one stock or index."""

    run_id: int
    instrument: Instrument
    #: The side to open, or None.
    side: Side | None
    #: The candle's close.
    price: float
    #: When the candle closed, and when an entry on it is too old to take.
    at: datetime
    until: datetime
    levels: Levels
    #: Whether an open buy, or an open sell, has turned against its trade.
    against_buy: bool
    against_sell: bool
    #: The indicator line a trailing stop follows, if any.
    line: float | None
    #: Why the side was signalled, and how strongly it asks to go before others.
    why: str = ""
    strength: float = 0.0
    #: How good the signal looks, from 0 to 100, or None when that is not known.
    score: float | None = None
    #: Whether the entry rules still agree with an open buy, or with an open sell.
    still_buy: bool = False
    still_sell: bool = False
    #: The levels that open a trade before the next candle closes.
    crosses: tuple[Cross, ...] = ()


#: Why the day so far keeps a setup out of a signal, in the words of the page.
_REFUSED = {
    "limit_unknown": "its daily price limit is not known.",
    "near_limit": "it is too close to its daily price limit.",
    "moved_too_far": "it has already moved more today than you allow.",
    "against_nifty": "NIFTY is going the other way.",
    "low_score": "its score is below the lowest you take.",
}

#: The candle each setup last read for each stock, so one is not acted on twice.
_read: dict[tuple[int, Instrument], int] = {}
#: Longer than any run of market holidays, so a swing setup's last candle is still known after one.
_READ_KEPT = 15 * 24 * 3600

#: Appended here and emptied by the desk. A deque's append and popleft are one step each.
#: Readings that belong together arrive as one tuple.
found: deque[tuple[Reading, ...]] = deque(maxlen=2000)


def setup_of(run: Mapping[str, Any]) -> dict[str, Any]:
    """A run's setup as it is saved now.

    Raises:
        SetupError: When it can no longer be read.
    """
    saved = trade_setups_db.get_setup(run["user_id"], run["setup_id"])
    if saved is None:
        raise SetupError("This strategy is no longer saved.")
    return parse_setup(complete(saved["config"], run["kind"]), run["kind"])


def watched(run: Mapping[str, Any], setup: Mapping[str, Any], day: date) -> dict[Instrument, str]:
    """What a setup watches today, each with the side it may trade: buy, sell or both."""
    if run["kind"] == "option":
        index = setup["option"]["index"]
        return {(index, INDEXES[index][1]): "both"}
    if setup["entry"]["stocks"] == "chosen":
        return {(symbol, "NSE"): "both" for symbol in split_symbols(setup["entry"]["symbols"])}
    kind = "swing" if run["kind"] == "swing" else "stock"
    listed = stock_filter_db.get_list(run["user_id"], day, kind)
    stocks = [] if listed is None else listed["stocks"]
    return {(row["symbol"], "NSE"): row["side"] for row in stocks if not row["removed"]}


def _allowed(run: Mapping[str, Any], setup: Mapping[str, Any], day: date) -> dict[Instrument, str]:
    """What a setup may open a trade in now.

    Nothing of the swing list until its stocks have been held to today's prices, because one of
    them may have fallen since the close it was listed on.
    """
    if run["kind"] == "swing" and setup["entry"]["stocks"] != "chosen":
        listed = stock_filter_db.get_list(run["user_id"], day, "swing")
        if listed is None or not stock_filter_db.is_checked(listed):
            return {}
    return watched(run, setup, day)


def _listed_since(run: Mapping[str, Any], setup: Mapping[str, Any], day: date) -> dict[str, int]:
    """The minute each stock joined today's list, for a setup that asks. Read only for those."""
    if not setup["entry"].get("late") or setup["entry"]["stocks"] == "chosen":
        return {}
    listed = stock_filter_db.get_list(run["user_id"], day)
    stocks = [] if listed is None else listed["stocks"]
    return {row["symbol"]: _minute_of(row["joined_at"]) for row in stocks}


def _minute_of(when: datetime) -> int:
    return when.hour * 60 + when.minute


def _since_start(run: Mapping[str, Any], day: date) -> int:
    """The minute a setup was started, when that was today; else the opening."""
    started = run["started_at"]
    return _minute_of(started) if started.date() == day else MARKET_OPEN


def candle_due(setup: Mapping[str, Any], minute: int) -> bool:
    """Whether one of a setup's candles closed at a minute of the day."""
    size = CANDLE_MINUTES[setup["entry"]["candle"]]
    return MARKET_OPEN < minute <= MARKET_CLOSE and (minute - MARKET_OPEN) % size == 0


class _Candles:
    """The candles of one pass, each stock read from the broker once however many setups watch it."""

    def __init__(self, api_key: str, now: datetime, *, live: bool) -> None:
        self.api_key = api_key
        #: Whether candles may be built from live prices.
        self.live = live
        self.today = now.date()
        self.closed_by = int(now.timestamp())
        self.read: dict[tuple[Instrument, int], Candles | None] = {}

    def of(self, instrument: Instrument, minutes: int) -> Candles | None:
        key = (instrument, minutes)
        if key not in self.read:
            self.read[key] = self._load(instrument, minutes)
        return self.read[key]

    def _load(self, instrument: Instrument, minutes: int) -> Candles | None:
        if not self.live or minutes == past_candles.WHOLE_DAY:
            return self.ask(instrument, minutes)
        ready = live_candles.newest.read(instrument, minutes, self.closed_by)
        if ready is not None:
            return ready
        candles = self.ask(instrument, minutes)
        if candles is not None and len(candles):
            live_candles.newest.keep(instrument, minutes, candles)
        return candles

    def ask(self, instrument: Instrument, minutes: int) -> Candles | None:
        """The broker's own candles."""
        symbol, exchange = instrument
        daily = minutes == past_candles.WHOLE_DAY
        before = prev_trading_day(self.today)
        back = _SWING_WARM_UP_DAYS if daily else _WARM_UP_DAYS
        stock = (exchange, symbol, minutes)
        past = past_candles.load(stock, before - timedelta(days=back), before, self.api_key)
        if daily or past is None:
            return past
        return past_candles.with_today(stock, past, self.today, self.closed_by, self.api_key)


def _known(value: Any) -> float | None:
    number = float(value)
    return number if number == number else None  # noqa: PLR0124 - only a blank differs from itself


#: The side of a stock's last stop loss today, or None after another exit, and how many there were.
Stopped = tuple[Side | None, int]


def stopped_today(user_id: str, today: date) -> dict[tuple[int, Instrument], Stopped]:
    """Each setup's stop losses so far today, by stock."""
    midnight = datetime.combine(today, datetime.min.time())
    found: dict[tuple[int, Instrument], Stopped] = {}
    for row in store.closed_between(user_id, midnight, midnight + timedelta(days=1)):
        if is_kept(row["config"]):
            continue
        key = (row["run_id"], (row["signal_symbol"], row["signal_exchange"]))
        count = found.get(key, (None, 0))[1]
        by_stop = row["exit_reason"] in STOP_EXITS
        found[key] = (Side(row["side"]), count + 1) if by_stop else (None, count)
    return found


def _entry(
    prepared: simulate.Prepared,
    setup: Mapping[str, Any],
    allowed: str,
    stopped: Stopped | None,
    late: bool,
) -> tuple[Side | None, str]:
    """The side a candle's close opens, and why when no candle says so.

    That is one more try after a stop loss, or a signal that came before the stock was watched.
    """
    side = Side.BUY if prepared.buy[-1] else Side.SELL if prepared.sell[-1] else None
    why = ""
    if side is None:
        side, why = simulate.again_side(setup["entry"], stopped, prepared, -1), reasons.AGAIN
    if side is None and late and stopped is None:
        side, why = simulate.agreed_side(prepared, -1), reasons.LATE
    if side is None or allowed not in ("both", side.value.lower()):
        return None, ""
    return side, why


def _crosses(
    prepared: simulate.Prepared, setup: Mapping[str, Any], allowed: str, today: simulate.Today
) -> tuple[Cross, ...]:
    """The levels a candle leaves to be crossed, on the sides the day allows."""
    candles, last = prepared.candles, len(prepared.candles) - 1
    found = []
    for side, value in ((Side.BUY, prepared.cross_buy[-1]), (Side.SELL, prepared.cross_sell[-1])):
        level = _known(value)
        if level is None or allowed not in ("both", side.value.lower()):
            continue
        if simulate.refused_by_day(setup["entry"], side, level, today) is None:
            words = reasons.why(setup["entry"], candles, last, side, crossed=True)
            found.append(Cross(side, level, words, score_of(prepared, side)))
    return tuple(found)


def score_of(prepared: simulate.Prepared, side: Side) -> float | None:
    """How good a trade on a side looks at the newest candle."""
    return _known(prepared.scores_at(-1)[0 if side is Side.BUY else 1])


def levels_of(prepared: simulate.Prepared) -> Levels:
    """What a stop loss placed after the newest candle may need."""
    return Levels(
        _known(prepared.atr[-1]), _known(prepared.range_high[-1]), _known(prepared.range_low[-1])
    )


def _some(symbols: list[str]) -> str:
    """The first few names, and how many more there are."""
    rest = len(symbols) - _MOST_NAMED
    names = ", ".join(symbols[:_MOST_NAMED])
    return f"{names} and {rest} more" if rest > 0 else names


class _Pass:
    """One look at the candles that have just closed."""

    def __init__(self, user_id: str, now: datetime, *, live: bool) -> None:
        self.now = now
        self.api_key = scan.api_key_for(user_id)
        self.candles = _Candles(self.api_key, now, live=live)
        self._nifty: list[bool | None] = []
        self._bands: dict[str, float] | None = None
        self.stopped = stopped_today(user_id, now.date())
        #: Signals the day keeps the setup being read out of, by why.
        self.refused: defaultdict[str, list[str]] = defaultdict(list)
        #: Stocks whose signal came before this candle and still holds.
        self.passed: list[str] = []

    def nifty_up(self) -> bool | None:
        if not self._nifty:
            nifty = market.prices([("NIFTY", "NSE_INDEX")], self.api_key).get(
                ("NIFTY", "NSE_INDEX")
            )
            self._nifty.append(None if nifty is None else nifty.change_up)
        return self._nifty[0]

    def today(
        self, entry: Mapping[str, Any], prepared: simulate.Prepared, symbol: str
    ) -> simulate.Today:
        """What a stock's signal is held against. Only what the setup asks about is read."""
        if entry.get("near_limit_pct") and self._bands is None:
            self._bands = price_bands.current()
        return simulate.Today(
            float(prepared.last_close[-1]),
            self.nifty_up() if entry.get("with_nifty") else None,
            None if self._bands is None else self._bands.get(symbol),
            prepared.scores_at(-1),
        )

    def look(
        self, run: Mapping[str, Any], setup: Mapping[str, Any], holding: Iterable[Instrument]
    ) -> str:
        """Read every stock a setup watches or holds. Returns what the trader should know."""
        size = CANDLE_MINUTES[setup["entry"]["candle"]]
        swing = run["kind"] == "swing"
        minutes = past_candles.WHOLE_DAY if swing else 5 if size >= 5 else 1  # noqa: PLR2004 - minutes
        allowed = _allowed(run, setup, self.now.date())
        most = setup["entry"].get("most_stocks", MOST_WATCHED)
        listed = list(allowed)[:most]
        entries = swing or simulate.may_enter_at(
            setup["times"], self.now.hour * 60 + self.now.minute
        )
        expected = self._newest(minutes)
        holding = list(holding)
        ranked = setup["entry"].get("first", "list") != "list"
        # What is held comes first, because closing a trade matters more than opening one.
        instruments = dict.fromkeys([*holding, *listed])
        missing = 0
        self.refused.clear()
        self.passed.clear()
        since = _listed_since(run, setup, self.now.date())
        started = _since_start(run, self.now.date())
        minute = _minute_of(self.now)
        asking: list[Reading] = []
        for instrument in instruments:
            if _read.get((run["id"], instrument)) == expected:
                continue
            candles = self.candles.of(instrument, minutes)
            if candles is None or not len(candles) or int(candles.time[-1]) != expected:
                # Without the newest candle, the last one says nothing about now.
                missing += 1
                continue
            may = allowed.get(instrument, "") if entries and instrument in listed else ""
            watched_from = max(since.get(instrument[0], MARKET_OPEN), started)
            late = simulate.just_listed(setup["entry"], watched_from, minute)
            reading = self._read(run, setup, instrument, may, candles, late)
            _read[run["id"], instrument] = expected
            if reading.side is None or instrument in holding or not ranked:
                found.append((reading,))
            else:
                asking.append(reading)
        # Handed over together, so the strongest signal can be taken first.
        if asking:
            found.append(tuple(asking))
        words = []
        if missing:
            words.append(f"Your broker sent no fresh candles for {missing} of {len(instruments)}.")
        if len(allowed) > most:
            words.append(f"Watching the first {most} of {len(allowed)} stocks.")
        if not allowed:
            words.append(
                "The swing stocks wait for a check against today's prices."
                if swing
                else "No stocks are on today's list yet."
            )
        for why, symbols in self.refused.items():
            words.append(f"Signal in {', '.join(symbols)} not traded: {_REFUSED[why]}")
        waiting = [symbol for symbol in self.passed if (symbol, "NSE") not in holding]
        if waiting:
            words.append(f"{_some(waiting)}: the signal came earlier, so a trade needs a new one.")
        return " ".join(words)

    def _newest(self, minutes: int) -> int:
        """When the newest closed candle started."""
        if minutes == past_candles.WHOLE_DAY:
            before = prev_trading_day(self.now.date())
            midnight = datetime.combine(before, datetime.min.time(), tzinfo=self.now.tzinfo)
            return int(midnight.timestamp()) + MARKET_OPEN * 60
        return int(self.now.timestamp()) // 60 * 60 - minutes * 60

    def _read(
        self,
        run: Mapping[str, Any],
        setup: Mapping[str, Any],
        instrument: Instrument,
        allowed: str,
        candles: Candles,
        late: bool,
    ) -> Reading:
        prepared = simulate.prepare(setup, candles)
        entry = setup["entry"]
        wait = 30 if run["kind"] == "swing" else CANDLE_MINUTES[entry["candle"]]
        at = stored(self.now)
        side, own_why, refused = None, "", ""
        crosses: tuple[Cross, ...] = ()
        if allowed:
            stopped = self.stopped.get((run["id"], instrument))
            side, own_why = _entry(prepared, setup, allowed, stopped, late)
            agreed = simulate.agreed_side(prepared, -1)
            if side is None and stopped is None and agreed is not None:
                if allowed in ("both", agreed.value.lower()):
                    self.passed.append(instrument[0])
            wants_level = entry.get("when") == "cross"
            if side is not None or wants_level:
                today = self.today(entry, prepared, instrument[0])
                if wants_level:
                    crosses = _crosses(prepared, setup, allowed, today)
                if side is not None:
                    price = float(candles.close[-1])
                    refused = simulate.refused_by_day(entry, side, price, today) or ""
        if refused:
            self.refused[refused].append(instrument[0])
            side = None
        why = ""
        if side is not None:
            why = own_why or reasons.why(entry, candles, len(candles) - 1, side)
        return Reading(
            run_id=run["id"],
            instrument=instrument,
            side=side,
            price=float(candles.close[-1]),
            at=at,
            until=at + timedelta(minutes=wait),
            levels=levels_of(prepared),
            against_buy=bool(prepared.against_buy[-1]),
            against_sell=bool(prepared.against_sell[-1]),
            line=_known(prepared.line[-1]),
            why=why,
            strength=simulate.first_strength(entry, prepared, len(candles) - 1, side or Side.BUY),
            score=None if side is None else score_of(prepared, side),
            still_buy=bool(prepared.still_buy[-1]),
            still_sell=bool(prepared.still_sell[-1]),
            crosses=crosses,
        )


def _due(run: Mapping[str, Any], setup: Mapping[str, Any], now: datetime) -> bool:
    minute = now.hour * 60 + now.minute
    if run["kind"] == "swing":
        # A little later still counts, so a computer that was asleep does not miss the day.
        start = minutes_of(setup["times"]["first_entry"])
        return start <= minute < start + _SWING_LATE
    return simulate.trades_on(setup["times"], now.date()) and candle_due(setup, minute)


def look(user_id: str, now: datetime) -> None:
    """Read the candles of every running setup that has one closing now."""
    running, due = [], []
    for run in store.list_runs(user_id):
        if run["status"] != "on":
            continue
        try:
            setup = setup_of(run)
        except SetupError as error:
            store.change_run(run["id"], note=f"{NOT_TRADING}{error}"[:500])
            continue
        running.append((run, setup))
        if _due(run, setup, now):
            due.append((run, setup))
    intraday = [(run, setup) for run, setup in running if run["kind"] != "swing"]
    live = bool(intraday) and settings.load(user_id)["live_candles"]
    if not due and not live:
        return
    holding: dict[int, list[Instrument]] = {}
    for trade in store.active_trades(user_id):
        holding.setdefault(trade["run_id"], []).append(
            (trade["signal_symbol"], trade["signal_exchange"])
        )
    try:
        reading = _Pass(user_id, now, live=live)
        for run, setup in due:
            words = reading.look(run, setup, holding.get(run["id"], []))
            store.change_run(run["id"], note=words[:500])
    except (scan.ScanError, past_candles.CandlesUnavailable) as error:
        for run, _setup in due:
            store.change_run(run["id"], note=f"{NOT_TRADING}{error}"[:500])
        return
    if live:
        _keep_live(reading.candles, intraday, holding)


def _keep_live(
    candles: _Candles,
    running: list[tuple[dict[str, Any], dict[str, Any]]],
    holding: Mapping[int, list[Instrument]],
) -> None:
    """Hear every stock being watched, and check built candles while nothing else is read."""
    wanted: set[Instrument] = set()
    for run, setup in running:
        most = setup["entry"].get("most_stocks", MOST_WATCHED)
        wanted.update(list(watched(run, setup, candles.today))[:most], holding.get(run["id"], []))
    newest = live_candles.newest
    newest.feed.follow(wanted, candles.api_key)
    newest.forget_before(live_candles.day_of(candles.closed_by))
    if candles.read:
        return
    for instrument, minutes in newest.unchecked(_CHECKS):
        try:
            broker = candles.ask(instrument, minutes)
        except past_candles.CandlesUnavailable as error:
            logger.info("Live candles could not be checked: %s", error)
            return
        if broker is not None:
            newest.check(instrument, minutes, broker)


def _forget_old(now: datetime) -> None:
    """Drop what stopped setups read, which nothing asks for again."""
    oldest = now.timestamp() - _READ_KEPT
    for key in [key for key, candle in _read.items() if candle < oldest]:
        del _read[key]


def tick() -> None:
    """The recurring job, a few times a minute, because a broker's newest candle can come late."""
    now = now_ist()
    if not is_trading_day(now.date()):
        return
    if not MARKET_OPEN < now.hour * 60 + now.minute <= MARKET_CLOSE:
        return
    _forget_old(now)
    try:
        for user_id in store.users_with_runs():
            look(user_id, now)
    except Exception:
        logger.exception("Reading candles for running strategies failed")
    finally:
        remove_all_scoped_sessions()
