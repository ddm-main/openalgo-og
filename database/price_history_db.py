"""Storage for the past candles a broker has already sent, so they are not downloaded again."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import Date, DateTime, Integer, LargeBinary, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from database.engine_factory import create_db_engine
from utils.logging import get_logger

logger = get_logger(__name__)

engine = create_db_engine()

#: Series kept, the ones used last. A series is one symbol at one candle size.
KEEP_SERIES = 3000


class Base(DeclarativeBase):
    """The table of this module."""


class SavedHistory(Base):
    """One symbol's past candles at one candle size, packed, with the dates they cover."""

    __tablename__ = "saved_price_history"
    __table_args__ = (
        UniqueConstraint(
            "broker", "exchange", "symbol", "interval", name="uq_saved_price_history_series"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    broker: Mapped[str] = mapped_column(String(40), nullable=False)
    exchange: Mapped[str] = mapped_column(String(16), nullable=False)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    interval: Mapped[str] = mapped_column(String(8), nullable=False)
    first_day: Mapped[date] = mapped_column(Date, nullable=False)
    last_day: Mapped[date] = mapped_column(Date, nullable=False)
    packed: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    #: When the last saved day was last compared with the broker's, in IST.
    checked_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)


@dataclass(frozen=True, slots=True)
class Series:
    """Which candles: one broker's, for one symbol, at one candle size."""

    broker: str
    exchange: str
    symbol: str
    interval: str


@dataclass(frozen=True, slots=True)
class Saved:
    """What is saved of a series."""

    first_day: date
    last_day: date
    packed: bytes
    checked_at: datetime


def _find(session: Session, series: Series) -> SavedHistory | None:
    return (
        session.query(SavedHistory)
        .filter_by(
            broker=series.broker,
            exchange=series.exchange,
            symbol=series.symbol,
            interval=series.interval,
        )
        .one_or_none()
    )


def read(series: Series) -> Saved | None:
    """What is saved of a series, or None."""
    # A session of its own: the agent's tools call from a thread no request teardown covers.
    with Session(engine) as session:
        row = _find(session, series)
        if row is None:
            return None
        return Saved(row.first_day, row.last_day, row.packed, row.checked_at)


def save(series: Series, saved: Saved) -> None:
    """Replace what is saved of a series, and drop the series used longest ago when full."""
    with Session(engine) as session:
        row = _find(session, series)
        added = row is None
        if row is None:
            row = SavedHistory(
                broker=series.broker,
                exchange=series.exchange,
                symbol=series.symbol,
                interval=series.interval,
            )
            session.add(row)
        row.first_day = saved.first_day
        row.last_day = saved.last_day
        row.packed = saved.packed
        row.checked_at = saved.checked_at
        session.flush()
        if added:
            newest = session.query(SavedHistory.id).order_by(
                SavedHistory.checked_at.desc(), SavedHistory.id.desc()
            )
            old = [row_id for (row_id,) in newest.offset(KEEP_SERIES)]
            if old:
                session.query(SavedHistory).filter(SavedHistory.id.in_(old)).delete()
        session.commit()


def init_db() -> None:
    """Create the table when it is not there."""
    from database.db_init_helper import init_db_with_logging

    init_db_with_logging(Base, engine, "Price History DB", logger)
