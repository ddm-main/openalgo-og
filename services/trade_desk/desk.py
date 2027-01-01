"""Manages every running setup's trades, a few seconds apart. The only place that sends its orders."""

from __future__ import annotations

import threading
from collections import Counter
from dataclasses import asdict, replace
from datetime import datetime, timedelta

from database import trade_desk_db as store
from services.risk import Side
from services.risk.day_limits import DayEnd, DayState, judge_money, stricter
from services.stock_filter import scan
from services.stock_filter.clock import now_ist
from services.trade_desk import (
    adding,
    book,
    by_hand,
    carrying,
    closing,
    crossings,
    market,
    opening,
    signals,
)
from services.trade_desk.context import Context, Row, judged, open_gain
from services.trade_desk.opening import Want
from services.trade_desk.settings import total_limit
from services.trade_desk.signals import Reading
from services.trade_setups import manage
from services.trade_setups.keeping import is_kept
from services.trade_setups.manage import ExitReason
from services.trade_setups.rules import MARKET_OPEN
from services.trade_setups.settings import SetupError
from utils.db_sessions import remove_all_scoped_sessions
from utils.logging import get_logger
from utils.trading_calendar import is_trading_day

logger = get_logger(__name__)

#: Seconds between passes.
EVERY = 3
#: Orders are still followed for a few minutes after the market closes.
_LAST_LOOK = signals.MARKET_CLOSE + 10

#: Trades to open the other way once an option's closing order has filled, by trade.
_flips: dict[int, Want] = {}
#: Signals that wait for a closing trade to make room or for a price, by run and instrument.
_waiting: dict[tuple[int, market.Instrument], Want] = {}

#: When live prices were last read for a trader, shown beside the open trades.
priced_at: dict[str, datetime] = {}

#: Held for a trader's whole pass, and while the Sandbox is cleared.
passing = threading.Lock()


def forget(trade_ids: set[int]) -> None:
    """Drop what waits for trades that were cleared. The caller holds ``passing``."""
    for trade_id in trade_ids & set(_flips):
        del _flips[trade_id]


# --- The day -------------------------------------------------------------------


def start_day(ctx: Context) -> None:
    """Read each run's setup, and begin its counts afresh on a new day."""
    today = ctx.at.date()
    midnight = datetime.combine(today, datetime.min.time())
    monday = midnight - timedelta(days=today.weekday())
    for run_id, run in ctx.runs.items():
        try:
            setup = signals.setup_of(run)
        except SetupError as error:
            # Its trades keep the settings they were opened with, so they are still managed.
            store.change_run(run_id, note=f"{signals.NOT_TRADING}{error}"[:500])
            setup = None
        if run["day"] != today:
            week = store.net_between(ctx.user_id, run["setup_id"], run["mode"], monday, midnight)
            month = store.net_between(
                ctx.user_id, run["setup_id"], run["mode"], midnight.replace(day=1), midnight
            )
            state = DayState(
                open_trades=len(ctx.today_of(run_id)), week_before=week, month_before=month
            )
            run.update(day=today, state=book.state_to_dict(state), limits=None)
            store.change_run(run_id, day=today, state=run["state"], limits=None)
        if run["state"].get("ended") is not None:
            ctx.was_over.add(run_id)
        if setup is None:
            continue
        ctx.setups[run_id] = setup
        now = manage.day_limits(setup["limits"], setup["quantity"]["capital"])
        limits = now if run["limits"] is None else stricter(ctx.limits(run_id), now)
        if asdict(limits) != run["limits"]:
            run["limits"] = asdict(limits)
            store.change_run(run_id, limits=run["limits"])


_ENDED = {
    DayEnd.LOSS: "the day's loss limit was reached",
    DayEnd.PROFIT: "the day's profit target was reached",
    DayEnd.LOCK: "the day's profit was locked",
    DayEnd.STOPS: "the day's limit of stop losses was reached",
    DayEnd.LOSSES_IN_ROW: "too many trades in a row lost",
    DayEnd.TRADES: "the day's limit of trades was reached",
    DayEnd.WEEK: "the week's loss limit was reached",
    DayEnd.MONTH: "the month's loss limit was reached",
    DayEnd.TOTAL: "the loss limit for all strategies together was reached",
}


def _over_total(ctx: Context) -> set[str]:
    """The modes, Sandbox or Live, whose setups together lost what the trader allows a day."""
    limit = total_limit(ctx.user_id, ctx.at.date())
    if limit is None:
        return set()
    midnight = datetime.combine(ctx.at.date(), datetime.min.time())
    made: Counter[str] = Counter()
    for row in store.closed_between(ctx.user_id, midnight, midnight + timedelta(days=1)):
        made[row["mode"]] += row["gross"] - row["charges"]
    for row in ctx.trades:
        made[row["mode"]] += row["gross"] - row["charges"] + open_gain(row)
    return {mode for mode, money in made.items() if money <= -limit}


def judge_days(ctx: Context) -> None:
    """The day's money for each run, and closing its trades when the setup says so."""
    over = _over_total(ctx)
    for run_id, run in ctx.runs.items():
        rows = [row for row in ctx.today_of(run_id) if row["held"]]
        open_now = sum(row["gross"] - row["charges"] + open_gain(row) for row in rows)
        before = ctx.day(run_id)
        state = judge_money(before, ctx.limits(run_id), open_now)
        if run["mode"] in over and state.ended is None:
            state = replace(state, ended=DayEnd.TOTAL)
        ctx.set_day(run_id, state)
        if state.ended is not None and run_id not in ctx.was_over:
            ctx.alert(run_id, f"No more new trades today: {_ENDED[state.ended]}.")
        if state.ended is not None and _closes_all(ctx, run_id, state):
            _close_all(ctx, rows)
        elif _options_lost(ctx, run_id, rows):
            _close_all(ctx, rows)


def _closes_all(ctx: Context, run_id: int, state: DayState) -> bool:
    if state.ended is DayEnd.TOTAL:
        return bool(ctx.config["total_close"])
    if state.ended is None:
        return False
    # A setup that can no longer be read still closes its trades once its profit is locked.
    limits = ctx.setups.get(run_id, {}).get("limits", {})
    return manage.closes_all(limits, state.ended)


def _options_lost(ctx: Context, run_id: int, rows: list[Row]) -> bool:
    limit = ctx.setups.get(run_id, {}).get("limits", {}).get("open_loss")
    if limit is None or not limit["on"]:
        return False
    most = limit["rupees"]
    if limit["by"] == "percent":
        most = sum((row["entry_price"] or 0) * row["held"] for row in rows) * limit["percent"] / 100
    return most > 0 and sum(open_gain(row) for row in rows) <= -most


def _close_all(ctx: Context, rows: list[Row]) -> None:
    for row in rows:
        if row["status"] == "open" and not row["state"].get("closing"):
            ctx.mark(row, "closing", ExitReason.DAY_LIMIT.value)


# --- Orders and prices ---------------------------------------------------------------


def settle_orders(ctx: Context) -> set[int]:
    """Follow every order that is out. Returns the trades with a closing order still waiting."""
    rows = {row["id"]: row for row in ctx.trades}
    busy = set()
    for order in store.orders_of(rows, "sending", "working", "unknown"):
        row = rows[order["trade_id"]]
        if order["status"] == "working":
            outcome = closing.settle(ctx, row, order)
            waiting = outcome is None or outcome.status == "working"
        else:
            # "sending" can only be left by a stop in the middle of sending.
            closing.look_into(ctx, row, order)
            waiting = True
        # While more is being bought, what is already held is still watched.
        watched = order["kind"] == "add" and order["status"] == "working" and row["held"] > 0
        if waiting and order["kind"] != "stop" and not watched:
            busy.add(row["id"])
    return busy


def read_prices(ctx: Context, wants: list[Want], to_keep: list[Row]) -> None:
    wanted = {want.instrument for want in (*wants, *_flips.values(), *_waiting.values())}
    wanted |= crossings.waiting(set(ctx.runs), ctx.at)
    for row in (*ctx.trades, *to_keep):
        wanted |= {judged(row), (row["symbol"], row["exchange"])}
    ctx.prices = market.prices(wanted, ctx.api_key)
    if ctx.prices:
        priced_at[ctx.user_id] = ctx.at


# --- Signals ---------------------------------------------------------------------------------


def hear(ctx: Context, reading: Reading) -> Want | None:
    """Apply a closed candle to the trade it is about, or return the trade it asks for."""
    held = [
        row
        for row in ctx.of_run(reading.run_id)
        if (row["signal_symbol"], row["signal_exchange"]) == reading.instrument
    ]
    for row in held:
        if row["status"] == "open" and not is_kept(row["config"]):
            _hear_open(ctx, row, reading)
    crossings.keep(reading, held=bool(held) or reading.side is not None)
    if held or reading.side is None:
        return None
    return Want(
        reading.run_id,
        reading.instrument,
        reading.side,
        reading.price,
        reading.until,
        reading.levels,
        reading.why,
        reading.strength,
        score=reading.score,
    )


def _hear_open(ctx: Context, row: Row, reading: Reading) -> None:
    trade, levels = ctx.trade(row)
    bought = row["side"] == Side.BUY.value
    against = reading.against_buy if bought else reading.against_sell
    seen = ctx.prices.get(judged(row))
    price = reading.price if seen is None else seen.last
    reason = manage.on_candle(trade, price, ctx.clock(row), against, row["config"]["exits"])
    if reason is None:
        if judged(row) == reading.instrument:
            manage.follow_line(trade, price, reading.line)
            ctx.keep(row, trade, levels)
        if reading.still_buy if bought else reading.still_sell:
            ctx.agreeing.append(row)
        return
    if reason is ExitReason.OPPOSITE and row["config"].get("option", {}).get("flip"):
        _flips[row["id"]] = Want(
            row["run_id"],
            reading.instrument,
            Side.SELL if bought else Side.BUY,
            reading.price,
            reading.until,
            reading.levels,
            "the opposite signal closed the trade before it",
        )
    ctx.mark(row, "closing", reason.value)


def _flipped(ctx: Context) -> list[Want]:
    """The trades to open the other way whose first side has closed."""
    active = {row["id"] for row in ctx.trades}
    return [_flips.pop(trade_id) for trade_id in list(_flips) if trade_id not in active]


def _still_waiting(readings: list[Reading]) -> list[Want]:
    """The signals waiting for room or a price, without those a newer candle has replaced."""
    for reading in readings:
        _waiting.pop((reading.run_id, reading.instrument), None)
    wants = list(_waiting.values())
    # Each is put back if it must wait on, and says so itself once it is too old.
    _waiting.clear()
    return wants


# --- One pass ------------------------------------------------------------------------------------


def _answers(ctx: Context) -> None:
    """Act on what the trader said about trades OpenAlgo could not read."""
    for row in list(ctx.trades):
        answer = (row["change_asked"] or {}).get("held")
        if row["status"] != "check" or answer is None:
            continue
        unread = store.orders_of([row["id"]], "unknown", "sending")
        for order in unread:
            store.change_order(order["id"], status="cancelled", note="Answered by you.")
        ctx.change(row, change_asked=None)
        price = row["last_price"] or row["entry_price"]
        if not answer and row["held"] == 0:
            closing.never_opened(ctx, row, "you said it was not opened.")
        elif not answer:
            closing.reduced(ctx, row, row["held"], price, ExitReason.BY_HAND.value)
        elif row["held"] == 0:
            closing.opened(ctx, row, row["quantity"], price)
        else:
            ctx.change(row, status="open", note="")
            for order in unread:
                if order["kind"] == "add":
                    adding.answered(ctx, row, order)


def _pass(ctx: Context) -> None:
    start_day(ctx)
    _answers(ctx)
    busy = settle_orders(ctx)
    readings = [reading for _ in range(len(signals.found)) for reading in signals.found.popleft()]
    mine = [reading for reading in readings if reading.run_id in ctx.runs]
    to_keep = carrying.closed_to_keep(ctx)
    placed = by_hand.take(ctx.user_id)
    read_prices(
        ctx,
        [
            Want(each.run_id, each.instrument, each.side, each.price, each.until, each.levels)
            for each in mine
            if each.side is not None
        ]
        + placed,
        to_keep,
    )
    wants = [want for each in mine if (want := hear(ctx, each)) is not None]
    # Equals keep the order they were read in.
    wants.sort(key=lambda want: -want.strength)
    for row in list(ctx.trades):
        if row["status"] == "open" and row["id"] not in busy:
            closing.follow(ctx, row)
    judge_days(ctx)
    # Before another is judged, so that one between its two orders is counted as kept.
    for row in to_keep:
        carrying.buy_again(ctx, row)
    carrying.judge(ctx, busy)
    # A trade that is winning gets the money before a new one does.
    for row in ctx.agreeing + adding.waiting(ctx):
        adding.take(ctx, row)
    wants += _flipped(ctx)
    wants += crossings.crossed({key: price.last for key, price in ctx.prices.items()}, ctx.at)
    # What the trader placed goes before what a signal asks for.
    for want in placed + _still_waiting(mine) + wants:
        again = opening.take(ctx, want)
        if again is not None:
            _waiting[want.run_id, want.instrument] = again
    by_hand.done(ctx.user_id)


def _end_stopped(ctx: Context) -> None:
    for run_id, run in list(ctx.runs.items()):
        if run["status"] == "stopping" and not ctx.of_run(run_id):
            store.end_run(run_id, ctx.at)
            ctx.say(run_id, "Stopped.")


def tick() -> None:
    """The recurring job: one pass for each trader with a running setup."""
    now = now_ist()
    minute = now.hour * 60 + now.minute
    in_hours = is_trading_day(now.date()) and MARKET_OPEN <= minute < _LAST_LOOK
    try:
        for user_id in store.users_with_runs():
            with passing:
                try:
                    ctx = Context(user_id, scan.api_key_for(user_id), now)
                except scan.ScanError as error:
                    logger.warning("Running strategies cannot be managed: %s", error)
                    continue
                if in_hours:
                    _pass(ctx)
                _end_stopped(ctx)
    except Exception:
        logger.exception("Managing running strategies failed")
    finally:
        remove_all_scoped_sessions()
