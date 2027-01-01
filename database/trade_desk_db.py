"""Storage for running trade setups: the runs, their trades, every order sent, and what happened.

One job (``services.trade_desk.desk``) manages trades and is the only writer of
a trade's state. A page asks for something by setting a flag, such as
``close_asked``, which that job reads, so the two never change one value at once.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    case,
    func,
    text,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, scoped_session, sessionmaker

from database.engine_factory import create_db_engine
from utils.logging import get_logger

logger = get_logger(__name__)

engine = create_db_engine()
db_session = scoped_session(sessionmaker(autocommit=False, autoflush=False, bind=engine))

#: Lines of the activity log kept for each trader.
KEEP_EVENTS = 1000

#: A trade in one of these still needs managing.
ACTIVE = ("opening", "open", "check")


class Base(DeclarativeBase):
    """The tables of this module."""


class DeskRun(Base):
    """A setup switched on, Sandbox or Live, until the trader stops it."""

    __tablename__ = "desk_runs"
    __table_args__ = (
        # A setup runs once in each mode.
        Index(
            "uq_desk_run_on",
            "user_id",
            "setup_id",
            "mode",
            unique=True,
            sqlite_where=text("status != 'off'"),
            postgresql_where=text("status != 'off'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    setup_id: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    #: sandbox or live, fixed when the run starts.
    mode: Mapped[str] = mapped_column(String(8), nullable=False)
    #: The broker and account a Live run trades on, recorded when it starts.
    broker: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    account: Mapped[str | None] = mapped_column(String(80))
    #: on, stopping (closing its trades) or off.
    status: Mapped[str] = mapped_column(String(8), nullable=False)
    #: The day ``state`` and ``limits`` are about.
    day: Mapped[date | None] = mapped_column(Date)
    state: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    #: The day's limits as first used that day, so a looser one waits for the next.
    limits: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    #: What the trader should know now, such as why nothing is traded.
    note: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime)


class DeskTrade(Base):
    """One trade, with the settings it was opened under."""

    __tablename__ = "desk_trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(80), nullable=False)
    mode: Mapped[str] = mapped_column(String(8), nullable=False)
    #: What is bought or sold.
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    exchange: Mapped[str] = mapped_column(String(16), nullable=False)
    product: Mapped[str] = mapped_column(String(8), nullable=False)
    #: The order that opens it: BUY or SELL.
    action: Mapped[str] = mapped_column(String(4), nullable=False)
    #: Whose chart gave the signal, and the side it gave.
    signal_symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    signal_exchange: Mapped[str] = mapped_column(String(16), nullable=False)
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    #: opening, open, check (needs the trader), closed or missed.
    status: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    held: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    entry_price: Mapped[float | None] = mapped_column(Float)
    first_stop: Mapped[float | None] = mapped_column(Float)
    last_price: Mapped[float | None] = mapped_column(Float)
    #: The managed trade: its stop, target, best price and partial exits.
    state: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    gross: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    charges: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    exit_reason: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    note: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    #: Set by the page and cleared by the job.
    close_asked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    change_asked: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)


class DeskOrder(Base):
    """One order. Written before it is sent, so a restart never sends it twice."""

    __tablename__ = "desk_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trade_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    #: entry, exit or stop (the one kept at the exchange).
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    action: Mapped[str] = mapped_column(String(4), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    pricetype: Mapped[str] = mapped_column(String(8), nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    #: sending, working, filled, cancelled, refused or unknown.
    status: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    broker_order_id: Mapped[str | None] = mapped_column(String(80))
    filled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    average: Mapped[float | None] = mapped_column(Float)
    #: When a waiting limit order is to be cancelled.
    cancel_at: Mapped[datetime | None] = mapped_column(DateTime)
    note: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    sent_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class DeskEvent(Base):
    """A line of the activity log, in the trader's words."""

    __tablename__ = "desk_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    run_id: Mapped[int | None] = mapped_column(Integer)
    at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    #: info or problem.
    tone: Mapped[str] = mapped_column(String(8), nullable=False)
    text: Mapped[str] = mapped_column(String(500), nullable=False)


class DeskSettings(Base):
    """What holds for every setup together."""

    __tablename__ = "desk_settings"

    user_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class DeskOverride(Base):
    """A stock's own stop loss, target or quantity for one day."""

    __tablename__ = "desk_overrides"

    user_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(64), primary_key=True)
    values: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class DeskReview(Base):
    """The last morning review: each position held, and whether a rule says to exit."""

    __tablename__ = "desk_reviews"

    user_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class DeskDay(Base):
    """A day whose result was sent, so a restart never sends it again."""

    __tablename__ = "desk_days"

    user_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)


class DeskOpinion(Base):
    """What an AI said about a trade the rules allowed, kept to judge later whether it was right."""

    __tablename__ = "desk_opinions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    run_id: Mapped[int] = mapped_column(Integer, nullable=False)
    mode: Mapped[str] = mapped_column(String(8), nullable=False)
    at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    exchange: Mapped[str] = mapped_column(String(16), nullable=False)
    action: Mapped[str] = mapped_column(String(4), nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    stop: Mapped[float | None] = mapped_column(Float)
    target: Mapped[float | None] = mapped_column(Float)
    #: What the rules allowed, before a smaller trade was asked for.
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    #: take, smaller or skip; none when no AI answered.
    answer: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    model: Mapped[str] = mapped_column(String(200), nullable=False, default="")


class DeskOpinionResult(Base):
    """What a trade the AI check refused would have made, once its day was over."""

    __tablename__ = "desk_opinion_results"

    opinion_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    #: After charges, or None when it cannot be worked out.
    net: Mapped[float | None] = mapped_column(Float)


class DeskRound(Base):
    """What the Sandbox made until the trader started fresh, with every trade in it."""

    __tablename__ = "desk_rounds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    ended_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


def init_db() -> None:
    from database.db_init_helper import init_db_with_logging

    init_db_with_logging(Base, engine, "Trade Desk DB", logger)


def commit() -> None:
    try:
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


def _columns(values: Mapping[str, Any]) -> dict[Any, Any]:
    """Column values by name, in the type ``Query.update`` takes."""
    return dict(values)


def _dict(row: Any) -> dict[str, Any]:
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}


# --- Runs --------------------------------------------------------------------


def start_run(values: Mapping[str, Any]) -> int | None:
    """Switch a setup on. Returns None when it already runs in that mode."""
    from sqlalchemy.exc import IntegrityError

    row = DeskRun(status="on", **values)
    db_session.add(row)
    try:
        commit()
    except IntegrityError:
        logger.debug("The strategy already runs", exc_info=True)
        return None
    return row.id


def get_run(run_id: int) -> dict[str, Any] | None:
    row = db_session.get(DeskRun, run_id)
    return None if row is None else _dict(row)


def earlier_today(user_id: str, setup_id: int, mode: str, day: date) -> dict[str, Any] | None:
    """The day's counts of a setup that was stopped and is starting again the same day."""
    row = (
        db_session.query(DeskRun)
        .filter_by(user_id=user_id, setup_id=setup_id, mode=mode, day=day)
        .order_by(DeskRun.id.desc())
        .first()
    )
    return None if row is None else {"day": row.day, "state": row.state, "limits": row.limits}


def list_runs(user_id: str, kind: str | None = None) -> list[dict[str, Any]]:
    """The runs that are not off."""
    rows = db_session.query(DeskRun).filter(DeskRun.user_id == user_id, DeskRun.status != "off")
    if kind is not None:
        rows = rows.filter(DeskRun.kind == kind)
    return [_dict(row) for row in rows.order_by(DeskRun.id)]


def users_with_runs() -> list[str]:
    found = db_session.query(DeskRun.user_id).filter(DeskRun.status != "off").distinct()
    return sorted(user for (user,) in found)


def live_brokers(user_id: str) -> list[str]:
    """The broker of each Live run, for the check before a login to another one."""
    from sqlalchemy.exc import OperationalError

    rows = db_session.query(DeskRun.broker).filter(
        DeskRun.user_id == user_id, DeskRun.status != "off", DeskRun.mode == "live"
    )
    try:
        return [broker for (broker,) in rows]
    except OperationalError as error:
        # No table yet: nothing can be running.
        if "no such table" in str(error).lower():
            return []
        raise
    finally:
        db_session.remove()


def ask_stop(user_id: str, run_id: int) -> bool:
    """Ask for a run to close its trades and end. True for the call that changed it."""
    changed = (
        db_session.query(DeskRun)
        .filter_by(id=run_id, user_id=user_id, status="on")
        .update({"status": "stopping"}, synchronize_session=False)
    )
    commit()
    return changed > 0


def end_run(run_id: int, now: datetime) -> None:
    db_session.query(DeskRun).filter(DeskRun.id == run_id, DeskRun.status == "stopping").update(
        _columns({"status": "off", "stopped_at": now}), synchronize_session=False
    )
    commit()


def change_run(run_id: int, **values: Any) -> None:
    """Write the job's own columns. Never ``status``, which the page may be changing."""
    if "status" in values:
        raise ValueError("A run's status changes through ask_stop and end_run")
    db_session.query(DeskRun).filter(DeskRun.id == run_id).update(
        _columns(values), synchronize_session=False
    )
    commit()


# --- Trades ------------------------------------------------------------------


def _keep_state(run_id: int, state: Mapping[str, Any]) -> None:
    db_session.query(DeskRun).filter(DeskRun.id == run_id).update(
        _columns({"state": dict(state)}), synchronize_session=False
    )


def add_trade(values: Mapping[str, Any], state: Mapping[str, Any]) -> int:
    """Add a trade together with its run's counts for the day."""
    row = DeskTrade(**values)
    db_session.add(row)
    _keep_state(values["run_id"], state)
    commit()
    return row.id


def end_trade(
    trade_id: int, run_id: int, state: Mapping[str, Any], values: Mapping[str, Any]
) -> None:
    """End a trade together with its run's counts for the day."""
    db_session.query(DeskTrade).filter(DeskTrade.id == trade_id).update(
        _columns(values), synchronize_session=False
    )
    _keep_state(run_id, state)
    commit()


def change_trade(trade_id: int, **values: Any) -> None:
    db_session.query(DeskTrade).filter(DeskTrade.id == trade_id).update(
        _columns(values), synchronize_session=False
    )
    commit()


def get_trade(user_id: str, trade_id: int) -> dict[str, Any] | None:
    row = db_session.query(DeskTrade).filter_by(id=trade_id, user_id=user_id).first()
    return None if row is None else _dict(row)


def active_trades(user_id: str) -> list[dict[str, Any]]:
    rows = db_session.query(DeskTrade).filter(
        DeskTrade.user_id == user_id, DeskTrade.status.in_(ACTIVE)
    )
    return [_dict(row) for row in rows.order_by(DeskTrade.id)]


def ask_change(user_id: str, trade_id: int, **values: Any) -> bool:
    """Leave a request on an open trade for the job. False when it is not open."""
    changed = (
        db_session.query(DeskTrade)
        .filter(
            DeskTrade.id == trade_id,
            DeskTrade.user_id == user_id,
            DeskTrade.status.in_(ACTIVE),
        )
        .update(_columns(values), synchronize_session=False)
    )
    commit()
    return changed > 0


def closed_between(user_id: str, first: datetime, last: datetime) -> list[dict[str, Any]]:
    """Trades that closed from ``first`` up to, not including, ``last``."""
    rows = db_session.query(DeskTrade).filter(
        DeskTrade.user_id == user_id,
        DeskTrade.status == "closed",
        DeskTrade.closed_at >= first,
        DeskTrade.closed_at < last,
    )
    return [_dict(row) for row in rows.order_by(DeskTrade.closed_at)]


def trades_between(user_id: str, first: datetime, last: datetime) -> list[dict[str, Any]]:
    """Trades that opened or closed from ``first`` up to, not including, ``last``, by when they opened."""
    opened = (DeskTrade.opened_at >= first) & (DeskTrade.opened_at < last)
    closed = (DeskTrade.closed_at >= first) & (DeskTrade.closed_at < last)
    rows = db_session.query(DeskTrade).filter(
        DeskTrade.user_id == user_id, DeskTrade.opened_at.is_not(None), opened | closed
    )
    return [_dict(row) for row in rows.order_by(DeskTrade.opened_at, DeskTrade.id)]


def runs_of(user_id: str) -> dict[int, tuple[str, int, str]]:
    """Every run there was, by its id: its kind, its setup and the name it ran under."""
    rows = db_session.query(DeskRun.id, DeskRun.kind, DeskRun.setup_id, DeskRun.name)
    return {row.id: (row.kind, row.setup_id, row.name) for row in rows.filter_by(user_id=user_id)}


def records(user_id: str, since: datetime | None = None) -> dict[tuple[int, str], dict[str, Any]]:
    """What each setup has made in each mode, by setup id and mode, from its closed trades.

    ``since`` counts only those closed from a moment on.
    """
    closed = [] if since is None else [DeskTrade.closed_at >= since]
    net = DeskTrade.gross - DeskTrade.charges
    rows = (
        db_session.query(
            DeskRun.setup_id,
            DeskTrade.mode,
            func.count(DeskTrade.id).label("trades"),
            func.sum(case((net > 0, 1), else_=0)).label("wins"),
            func.sum(net).label("net"),
            func.sum(DeskTrade.charges).label("charges"),
            func.count(func.date(DeskTrade.closed_at).distinct()).label("days"),
        )
        .join(DeskRun, DeskRun.id == DeskTrade.run_id)
        .filter(DeskTrade.user_id == user_id, DeskTrade.status == "closed", *closed)
        .group_by(DeskRun.setup_id, DeskTrade.mode)
    )
    return {
        (row.setup_id, row.mode): {
            "trades": row.trades,
            "wins": int(row.wins),
            "net": round(float(row.net), 2),
            "charges": round(float(row.charges), 2),
            "days": row.days,
        }
        for row in rows
    }


def results_of(user_id: str, setup_id: int) -> list[tuple[str, datetime, float]]:
    """Each closed trade of a setup: its mode, when it was asked for, and its profit after charges."""
    rows = (
        db_session.query(DeskTrade.mode, DeskTrade.created_at, DeskTrade.gross - DeskTrade.charges)
        .join(DeskRun, DeskRun.id == DeskTrade.run_id)
        .filter(
            DeskTrade.user_id == user_id,
            DeskTrade.status == "closed",
            DeskRun.setup_id == setup_id,
        )
    )
    return [(mode, asked_at, float(net)) for mode, asked_at, net in rows]


def net_between(user_id: str, setup_id: int, mode: str, first: datetime, last: datetime) -> float:
    """What a setup made in a mode from ``first`` up to ``last``, after charges."""
    total = (
        db_session.query(func.sum(DeskTrade.gross - DeskTrade.charges))
        .join(DeskRun, DeskRun.id == DeskTrade.run_id)
        .filter(
            DeskTrade.user_id == user_id,
            DeskTrade.mode == mode,
            DeskTrade.status == "closed",
            DeskTrade.closed_at >= first,
            DeskTrade.closed_at < last,
            DeskRun.setup_id == setup_id,
        )
        .scalar()
    )
    return float(total or 0.0)


def days_traded(user_id: str, setup_id: int, mode: str) -> int:
    """On how many days a setup closed a trade in a mode."""
    day = func.date(DeskTrade.closed_at)
    found = (
        db_session.query(day)
        .join(DeskRun, DeskRun.id == DeskTrade.run_id)
        .filter(
            DeskTrade.user_id == user_id,
            DeskTrade.status == "closed",
            DeskTrade.mode == mode,
            DeskRun.setup_id == setup_id,
        )
        .distinct()
    )
    return found.count()


# --- Orders ------------------------------------------------------------------


def add_order(values: Mapping[str, Any]) -> int:
    """Record an order about to be sent."""
    row = DeskOrder(status="sending", **values)
    db_session.add(row)
    commit()
    return row.id


def change_order(order_id: int, **values: Any) -> None:
    db_session.query(DeskOrder).filter(DeskOrder.id == order_id).update(
        _columns(values), synchronize_session=False
    )
    commit()


def orders_of(trade_ids: Iterable[int], *statuses: str) -> list[dict[str, Any]]:
    rows = db_session.query(DeskOrder).filter(DeskOrder.trade_id.in_(list(trade_ids)))
    if statuses:
        rows = rows.filter(DeskOrder.status.in_(statuses))
    return [_dict(row) for row in rows.order_by(DeskOrder.id)]


# --- Starting fresh ------------------------------------------------------------


def sandbox_trades(user_id: str) -> list[dict[str, Any]]:
    """Every Sandbox trade that opened, closed or not."""
    rows = db_session.query(DeskTrade).filter(
        DeskTrade.user_id == user_id,
        DeskTrade.mode == "sandbox",
        DeskTrade.entry_price.is_not(None),
    )
    return [_dict(row) for row in rows.order_by(DeskTrade.id)]


def rounds_of(user_id: str) -> list[dict[str, Any]]:
    """The rounds that ended, newest first."""
    rows = db_session.query(DeskRound).filter_by(user_id=user_id).order_by(DeskRound.id.desc())
    return [_dict(row) for row in rows]


def start_round(
    user_id: str,
    result: Mapping[str, Any] | None,
    money: Mapping[str, Any],
    now: datetime,
    clear_account: Callable[[], None],
) -> None:
    """Save the round that ends, clear its Sandbox trades and begin the counts of its runs again.

    ``clear_account`` empties the Sandbox account, which is in another database. It runs once
    everything here is written and before it is committed, so when it fails nothing here changes.
    ``result`` is None when nothing was traded, and then no round is saved.
    """
    trades = db_session.query(DeskTrade).filter_by(user_id=user_id, mode="sandbox")
    runs = db_session.query(DeskRun).filter_by(user_id=user_id, mode="sandbox")
    trade_ids = trades.with_entities(DeskTrade.id).scalar_subquery()
    run_ids = runs.with_entities(DeskRun.id).scalar_subquery()
    try:
        if result is not None:
            first = db_session.query(func.min(DeskTrade.created_at)).filter(
                DeskTrade.user_id == user_id, DeskTrade.mode == "sandbox"
            )
            db_session.add(
                DeskRound(
                    user_id=user_id,
                    started_at=first.scalar(),
                    ended_at=now,
                    result=dict(result),
                )
            )
        db_session.query(DeskOrder).filter(DeskOrder.trade_id.in_(trade_ids)).delete(
            synchronize_session=False
        )
        db_session.query(DeskEvent).filter(
            DeskEvent.user_id == user_id, DeskEvent.run_id.in_(run_ids)
        ).delete(synchronize_session=False)
        opinions = db_session.query(DeskOpinion).filter_by(user_id=user_id, mode="sandbox")
        # Ids are used again, so a result left behind would belong to a later opinion.
        db_session.query(DeskOpinionResult).filter(
            DeskOpinionResult.opinion_id.in_(
                opinions.with_entities(DeskOpinion.id).scalar_subquery()
            )
        ).delete(synchronize_session=False)
        opinions.delete(synchronize_session=False)
        trades.delete(synchronize_session=False)
        # A run that is off has no trades left to show.
        runs.filter(DeskRun.status == "off").delete(synchronize_session=False)
        runs.update(
            _columns({"day": None, "state": {}, "limits": None, "note": ""}),
            synchronize_session=False,
        )
        saved = {**get_settings(user_id), **money}
        db_session.merge(DeskSettings(user_id=user_id, config=saved))
        db_session.flush()
        clear_account()
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise
    # The rows were changed without the session's own copies of them.
    db_session.expire_all()


# --- Activity ------------------------------------------------------------------


def add_event(user_id: str, run_id: int | None, tone: str, words: str, now: datetime) -> None:
    db_session.add(DeskEvent(user_id=user_id, run_id=run_id, tone=tone, text=words[:500], at=now))
    commit()
    newest = db_session.query(DeskEvent.id).filter_by(user_id=user_id).order_by(DeskEvent.id.desc())
    oldest_kept = newest.offset(KEEP_EVENTS - 1).limit(1).scalar()
    if oldest_kept is not None:
        db_session.query(DeskEvent).filter(
            DeskEvent.user_id == user_id, DeskEvent.id < oldest_kept
        ).delete(synchronize_session=False)
        commit()


def add_opinion(values: Mapping[str, Any]) -> None:
    db_session.add(DeskOpinion(**values))
    commit()


def refusals_to_follow(user_id: str, since: datetime) -> list[dict[str, Any]]:
    """The trades the AI check refused since a moment whose result is not worked out yet."""
    done = db_session.query(DeskOpinionResult.opinion_id).scalar_subquery()
    rows = db_session.query(DeskOpinion).filter(
        DeskOpinion.user_id == user_id,
        DeskOpinion.answer == "skip",
        DeskOpinion.at >= since,
        DeskOpinion.id.not_in(done),
    )
    return [_dict(row) for row in rows.order_by(DeskOpinion.id)]


def save_refusal_result(opinion_id: int, net: float | None) -> None:
    db_session.merge(DeskOpinionResult(opinion_id=opinion_id, net=net))
    commit()


def opinions_of(user_id: str, setup_id: int) -> list[dict[str, Any]]:
    """Every AI opinion on a strategy's trades, the newest first, with what a refusal would have made."""
    rows = (
        db_session.query(DeskOpinion, DeskOpinionResult.net)
        .join(DeskRun, DeskRun.id == DeskOpinion.run_id)
        .outerjoin(DeskOpinionResult, DeskOpinionResult.opinion_id == DeskOpinion.id)
        .filter(DeskOpinion.user_id == user_id, DeskRun.setup_id == setup_id)
        .order_by(DeskOpinion.id.desc())
    )
    return [{**_dict(row), "would_have_made": net} for row, net in rows]


def list_events(user_id: str, limit: int = 100) -> list[dict[str, Any]]:
    rows = db_session.query(DeskEvent).filter_by(user_id=user_id).order_by(DeskEvent.id.desc())
    return [_dict(row) for row in rows.limit(limit)]


# --- Settings ------------------------------------------------------------------


def get_settings(user_id: str) -> dict[str, Any]:
    row = db_session.get(DeskSettings, user_id)
    return {} if row is None else dict(row.config)


def save_settings(user_id: str, config: Mapping[str, Any]) -> None:
    db_session.merge(DeskSettings(user_id=user_id, config=dict(config)))
    commit()


def get_overrides(user_id: str, day: date) -> dict[str, dict[str, Any]]:
    rows = db_session.query(DeskOverride).filter_by(user_id=user_id, day=day)
    return {row.symbol: dict(row.values) for row in rows}


def save_override(user_id: str, day: date, symbol: str, values: Mapping[str, Any] | None) -> None:
    """Keep a stock's own values for a day, or remove them. Those of past days go."""
    db_session.query(DeskOverride).filter(
        DeskOverride.user_id == user_id, DeskOverride.day < day - timedelta(days=7)
    ).delete(synchronize_session=False)
    if values is None:
        db_session.query(DeskOverride).filter_by(user_id=user_id, day=day, symbol=symbol).delete(
            synchronize_session=False
        )
    else:
        db_session.merge(DeskOverride(user_id=user_id, day=day, symbol=symbol, values=dict(values)))
    commit()


# --- The morning review ----------------------------------------------------------


def claim_day(user_id: str, day: date) -> bool:
    """Take the sending of a day's result. Only the first caller for a day may send it."""
    db_session.add(DeskDay(user_id=user_id, day=day))
    try:
        commit()
    except IntegrityError:
        return False
    return True


def day_claimed(user_id: str, day: date) -> bool:
    """Whether a day's result was already sent."""
    return db_session.get(DeskDay, (user_id, day)) is not None


def users_between(first: datetime, last: datetime) -> list[str]:
    """Everyone whose trades opened or closed between two moments, or whose setups are on."""
    opened = (DeskTrade.opened_at >= first) & (DeskTrade.opened_at < last)
    closed = (DeskTrade.closed_at >= first) & (DeskTrade.closed_at < last)
    traded = db_session.query(DeskTrade.user_id).filter(opened | closed).distinct()
    return sorted({user for (user,) in traded} | set(users_with_runs()))


def get_review(user_id: str) -> dict[str, Any] | None:
    row = db_session.get(DeskReview, user_id)
    return None if row is None else {"at": row.at, "result": row.result}


def save_review(user_id: str, now: datetime, result: Mapping[str, Any]) -> None:
    db_session.merge(DeskReview(user_id=user_id, at=now, result=dict(result)))
    commit()


def reviewed_users() -> list[str]:
    """Everyone the morning review may be for: who saved these settings or has a setup on."""
    saved = {user for (user,) in db_session.query(DeskSettings.user_id)}
    return sorted(saved | set(users_with_runs()))
