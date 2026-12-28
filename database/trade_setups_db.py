"""Storage for saved trade setups and their versions, past tests, and the candles those used."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    inspect,
    text,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, scoped_session, sessionmaker

from database.engine_factory import create_db_engine
from utils.logging import get_logger

if TYPE_CHECKING:
    from sqlalchemy import Engine

logger = get_logger(__name__)

engine = create_db_engine()
db_session = scoped_session(sessionmaker(autocommit=False, autoflush=False, bind=engine))

#: Finished tests kept for each trader, and replays, counted apart so that playing days never
#: pushes a test out. Then stocks whose candles are kept.
KEEP_TESTS = 50
KEEP_REPLAYS = 20
KEEP_CANDLES = 2500
#: Versions kept of each setup, the newest ones.
KEEP_VERSIONS = 50
#: Option contracts whose candles are kept.
KEEP_OPTION_CANDLES = 15_000
OPTION_EXCHANGE = "NFO"


class Base(DeclarativeBase):
    """The tables of this module."""


class TradeSetup(Base):
    """A saved setup, for stocks or for options."""

    __tablename__ = "trade_setups"
    __table_args__ = (UniqueConstraint("user_id", "kind", "name", name="uq_trade_setup_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    #: Left out of the lists until the trader asks for it. Null in a row older than the column.
    hidden: Mapped[bool | None] = mapped_column(Boolean, default=False)


class SetupVersion(Base):
    """A setup's settings from the moment they were saved until the next version."""

    __tablename__ = "trade_setup_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    setup_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    saved_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class TradeTest(Base):
    """One past test: what was asked, how far it is, and what it found."""

    __tablename__ = "trade_tests"
    __table_args__ = (
        # At most one test runs at a time.
        Index(
            "uq_trade_test_running",
            "status",
            unique=True,
            sqlite_where=text("status = 'running'"),
            postgresql_where=text("status = 'running'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    #: The setups by name as they were when the test began, and the test's own settings.
    request: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    #: running, done, failed or stopped.
    status: Mapped[str] = mapped_column(String(8), nullable=False)
    stage: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    done: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    problem: Mapped[str | None] = mapped_column(String(500))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class TestCandles(Base):
    """A stock's past candles, packed, with the dates they were asked for."""

    __tablename__ = "trade_test_candles"

    exchange: Mapped[str] = mapped_column(String(16), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(64), primary_key=True)
    minutes: Mapped[int] = mapped_column(Integer, primary_key=True)
    first_day: Mapped[date] = mapped_column(Date, nullable=False)
    last_day: Mapped[date] = mapped_column(Date, nullable=False)
    packed: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    saved_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class OptionDay(Base):
    """Every contract of one index's options on one day, packed, from NSE's daily file."""

    __tablename__ = "nse_option_days"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    index_name: Mapped[str] = mapped_column(String(20), primary_key=True)
    #: The index's closing price.
    index_close: Mapped[float] = mapped_column(Float, nullable=False)
    packed: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


def init_db() -> None:
    from database.db_init_helper import init_db_with_logging

    init_db_with_logging(Base, engine, "Trade Setups DB", logger)
    ensure_hiding()


def needs_hiding(target_engine: Engine | None = None) -> bool:
    """Whether the setups were saved before one could be hidden."""
    inspector = inspect(target_engine or engine)
    table = TradeSetup.__tablename__
    return table in inspector.get_table_names() and "hidden" not in {
        column["name"] for column in inspector.get_columns(table)
    }


def ensure_hiding(target_engine: Engine | None = None) -> bool:
    """Add ``trade_setups.hidden``. Run at startup and by upgrade/migrate_stock_filter.py.

    Returns:
        Whether anything was changed.
    """
    target_engine = target_engine or engine
    if not needs_hiding(target_engine):
        return False
    with target_engine.begin() as conn:
        conn.execute(text("ALTER TABLE trade_setups ADD COLUMN hidden BOOLEAN"))
    return True


def _commit() -> None:
    try:
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


# --- Setups ----------------------------------------------------------------


def list_setups(user_id: str, kind: str) -> list[dict[str, Any]]:
    rows = db_session.query(TradeSetup).filter_by(user_id=user_id, kind=kind)
    return [
        {
            "id": row.id,
            "name": row.name,
            "config": row.config,
            "updated_at": row.updated_at,
            "hidden": bool(row.hidden),
        }
        for row in rows.order_by(TradeSetup.id)
    ]


def users_with(kind: str) -> list[str]:
    """Everyone who has saved a setup of a kind."""
    rows = db_session.query(TradeSetup.user_id).filter_by(kind=kind).distinct()
    return sorted(user_id for (user_id,) in rows)


def get_setup(user_id: str, setup_id: int) -> dict[str, Any] | None:
    row = db_session.query(TradeSetup).filter_by(user_id=user_id, id=setup_id).first()
    if row is None:
        return None
    return {
        "id": row.id,
        "kind": row.kind,
        "name": row.name,
        "config": row.config,
        "updated_at": row.updated_at,
    }


def _keep_version(row: TradeSetup, before: tuple[dict[str, Any], datetime] | None) -> None:
    """Add a setup's settings to its versions, in the transaction that saves them.

    Args:
        row: The setup with its new settings.
        before: Its settings until now and when they were saved, or None for a new setup.
    """
    versions = db_session.query(SetupVersion).filter_by(setup_id=row.id)
    if before is not None and versions.first() is None:
        # Saved before versions were kept, or this first change would lose them.
        db_session.add(SetupVersion(setup_id=row.id, config=before[0], saved_at=before[1]))
    db_session.add(SetupVersion(setup_id=row.id, config=row.config, saved_at=row.updated_at))
    db_session.flush()
    kept = versions.order_by(SetupVersion.id.desc()).limit(KEEP_VERSIONS)
    oldest = min(version.id for version in kept)
    versions.filter(SetupVersion.id < oldest).delete(synchronize_session=False)


def list_versions(setup: Mapping[str, Any]) -> list[dict[str, Any]]:
    """A setup's versions, the newest first. One never changed has the one it was saved with."""
    rows = db_session.query(SetupVersion).filter_by(setup_id=setup["id"])
    found = [
        {"id": row.id, "config": row.config, "saved_at": row.saved_at}
        for row in rows.order_by(SetupVersion.id.desc())
    ]
    return found or [{"id": 0, "config": setup["config"], "saved_at": setup["updated_at"]}]


def save_setup(  # noqa: PLR0913 - a row is these six values
    user_id: str,
    kind: str,
    name: str,
    config: Mapping[str, Any],
    now: datetime,
    setup_id: int | None = None,
) -> int | None:
    """Add a setup, or change one. Returns its id, or None when it is not there or the name is taken."""
    before = None
    if setup_id is None:
        row = TradeSetup(user_id=user_id, kind=kind)
        db_session.add(row)
    else:
        found = db_session.query(TradeSetup).filter_by(user_id=user_id, kind=kind, id=setup_id)
        existing = found.first()
        if existing is None:
            return None
        row, before = existing, (existing.config, existing.updated_at)
    row.name, row.config, row.updated_at = name, dict(config), now
    try:
        db_session.flush()
        if before is None or before[0] != row.config:
            _keep_version(row, before)
        _commit()
    except IntegrityError:
        # The unique name decides, so two saves at once cannot both win.
        db_session.rollback()
        logger.debug("Strategy name already used", exc_info=True)
        return None
    return row.id


def set_hidden(user_id: str, setup_id: int, *, hidden: bool) -> bool:
    """Hide a setup from the lists, or show it again. False when it is not there."""
    changed = (
        db_session.query(TradeSetup)
        .filter_by(user_id=user_id, id=setup_id)
        .update({"hidden": hidden})
    )
    _commit()
    return changed > 0


def delete_setup(user_id: str, setup_id: int) -> bool:
    gone = db_session.query(TradeSetup).filter_by(user_id=user_id, id=setup_id).delete()
    if gone:
        db_session.query(SetupVersion).filter_by(setup_id=setup_id).delete()
    _commit()
    return gone > 0


# --- Tests -----------------------------------------------------------------


def begin_test(user_id: str, request: Mapping[str, Any], now: datetime) -> int | None:
    """Record a test as running. None while another is, which the table's index decides."""
    row = TradeTest(user_id=user_id, request=dict(request), status="running", started_at=now)
    db_session.add(row)
    try:
        _commit()
    except IntegrityError:
        logger.debug("A past test is already running", exc_info=True)
        return None
    return row.id


def note_progress(test_id: int, stage: str, done: int, total: int) -> bool:
    """Say how far a test is. False when it is no longer running, so the work should stop."""
    changed = (
        db_session.query(TradeTest)
        .filter_by(id=test_id, status="running")
        .update({"stage": stage, "done": done, "total": total})
    )
    _commit()
    return changed > 0


def finish_test(
    test_id: int,
    status: str,
    now: datetime,
    result: Mapping[str, Any] | None = None,
    problem: str | None = None,
) -> bool:
    """End a running test. False when it had already ended, such as by being stopped."""
    changed = (
        db_session.query(TradeTest)
        .filter_by(id=test_id, status="running")
        .update({"status": status, "finished_at": now, "result": result, "problem": problem})
    )
    _commit()
    return changed > 0


def running_tests() -> list[tuple[int, str, dict[str, Any]]]:
    """Every test still marked running, with its trader and what was asked."""
    rows = db_session.query(TradeTest).filter_by(status="running")
    return [(row.id, row.user_id, row.request) for row in rows]


def count_restart(test_id: int) -> int:
    """Note that OpenAlgo restarted during a test. Returns how often it has."""
    row = db_session.query(TradeTest).filter_by(id=test_id).one()
    restarts = int(row.request.get("restarts", 0)) + 1
    row.request = {**row.request, "restarts": restarts}
    _commit()
    return restarts


def _test(row: TradeTest) -> dict[str, Any]:
    return {
        "id": row.id,
        "request": row.request,
        "status": row.status,
        "stage": row.stage,
        "done": row.done,
        "total": row.total,
        "problem": row.problem,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
    }


def list_tests(user_id: str) -> list[dict[str, Any]]:
    """The trader's tests, newest first, without their results."""
    rows = db_session.query(TradeTest).filter_by(user_id=user_id).order_by(TradeTest.id.desc())
    return [_test(row) for row in rows.limit(KEEP_TESTS + KEEP_REPLAYS)]


def get_test(user_id: str, test_id: int) -> dict[str, Any] | None:
    row = db_session.query(TradeTest).filter_by(user_id=user_id, id=test_id).first()
    return None if row is None else {**_test(row), "result": row.result}


def stop_test(user_id: str, test_id: int, now: datetime) -> bool:
    changed = (
        db_session.query(TradeTest)
        .filter_by(user_id=user_id, id=test_id, status="running")
        .update({"status": "stopped", "finished_at": now})
    )
    _commit()
    return changed > 0


def delete_test(user_id: str, test_id: int) -> bool:
    """Remove a test that has ended."""
    gone = (
        db_session.query(TradeTest)
        .filter(
            TradeTest.user_id == user_id, TradeTest.id == test_id, TradeTest.status != "running"
        )
        .delete()
    )
    _commit()
    return gone > 0


def drop_old_tests(user_id: str) -> None:
    """Keep the newest ``KEEP_TESTS``, and the newest ``KEEP_REPLAYS`` replays."""
    rows = (
        db_session.query(TradeTest.id, TradeTest.request)
        .filter_by(user_id=user_id)
        .order_by(TradeTest.id.desc())
        .all()
    )
    replays = [test_id for test_id, request in rows if request.get("replay")]
    tests = [test_id for test_id, request in rows if not request.get("replay")]
    old = tests[KEEP_TESTS:] + replays[KEEP_REPLAYS:]
    if old:
        db_session.query(TradeTest).filter(TradeTest.id.in_(old)).delete()
        _commit()


# --- Candles ---------------------------------------------------------------


def get_candles(exchange: str, symbol: str, minutes: int) -> tuple[date, date, bytes] | None:
    row = db_session.get(TestCandles, (exchange, symbol, minutes))
    return None if row is None else (row.first_day, row.last_day, row.packed)


def save_candles(
    stock: tuple[str, str, int], days: tuple[date, date], packed: bytes, now: datetime
) -> None:
    """Replace a stock's candles. ``stock`` is its exchange, symbol and candle minutes."""
    exchange, symbol, minutes = stock
    db_session.merge(
        TestCandles(
            exchange=exchange,
            symbol=symbol,
            minutes=minutes,
            first_day=days[0],
            last_day=days[1],
            packed=packed,
            saved_at=now,
        )
    )
    _commit()


def drop_old_candles() -> None:
    """Keep the stocks and the option contracts saved last.

    They are counted apart, because an expired option can never be downloaded again.
    """
    for mine, most in (
        (TestCandles.exchange != OPTION_EXCHANGE, KEEP_CANDLES),
        (TestCandles.exchange == OPTION_EXCHANGE, KEEP_OPTION_CANDLES),
    ):
        newest = (
            db_session.query(TestCandles.saved_at)
            .filter(mine)
            .order_by(TestCandles.saved_at.desc())
        )
        oldest_kept = newest.offset(most - 1).limit(1).scalar()
        if oldest_kept is not None:
            db_session.query(TestCandles).filter(mine, TestCandles.saved_at < oldest_kept).delete()
    _commit()


# --- NSE's option contracts ----------------------------------------------------


def get_option_day(index: str, day: date) -> tuple[float, bytes] | None:
    """An index's close and its packed contracts on a day."""
    row = db_session.get(OptionDay, (day, index))
    return None if row is None else (row.index_close, row.packed)


def save_option_days(day: date, found: Mapping[str, tuple[float, bytes]]) -> None:
    """Save one day's file: each index's close and its packed contracts."""
    for index, (close, packed) in found.items():
        db_session.merge(OptionDay(day=day, index_name=index, index_close=close, packed=packed))
    _commit()
