"""Storage for the day's stock list: NSE's daily figures, the filters, and each day's list.

A day's figures and the note that the day is loaded are written in one
transaction, so a day is either complete or absent.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, scoped_session, sessionmaker

from database.engine_factory import create_db_engine
from utils.logging import get_logger

logger = get_logger(__name__)

engine = create_db_engine()
db_session = scoped_session(sessionmaker(autocommit=False, autoflush=False, bind=engine))


class Base(DeclarativeBase):
    """The tables of this module."""


#: Loaded days kept. A scan needs 31, and a past test 30 more than the days it covers.
KEEP_DAYS = 100


class NseDailyFile(Base):
    """One date's daily file. ``shares`` is 0 when NSE held no session that day."""

    __tablename__ = "nse_daily_files"

    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    shares: Mapped[int] = mapped_column(Integer, nullable=False)
    loaded_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class NseDailyShare(Base):
    """One share's figures for one day, in rupees and shares."""

    __tablename__ = "nse_daily_shares"

    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    previous_close: Mapped[float] = mapped_column(Float, nullable=False)
    open: Mapped[float] = mapped_column(Float, nullable=False)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, nullable=False)
    traded_value: Mapped[float] = mapped_column(Float, nullable=False)
    high_52w: Mapped[float | None] = mapped_column(Float)
    low_52w: Mapped[float | None] = mapped_column(Float)
    market_cap: Mapped[float] = mapped_column(Float, nullable=False)


class NseDayRange(Base):
    """One share's highest and lowest price for one day, which past tests use."""

    __tablename__ = "nse_day_ranges"

    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    high: Mapped[float] = mapped_column(Float, nullable=False)
    low: Mapped[float] = mapped_column(Float, nullable=False)


class NsePriceChange(Base):
    """A split, bonus or similar: prices and volumes before ``ex_date`` do not compare with later ones."""

    __tablename__ = "nse_price_changes"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    ex_date: Mapped[date] = mapped_column(Date, primary_key=True)
    purpose: Mapped[str] = mapped_column(String(128), nullable=False)


class NsePriceBand(Base):
    """How far one share may move in a day, in percent; null for one without a limit."""

    __tablename__ = "nse_price_bands"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    percent: Mapped[float | None] = mapped_column(Float)
    saved_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class NseDelivery(Base):
    """The percentage of one share's volume that was delivered on one day."""

    __tablename__ = "nse_deliveries"

    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    percent: Mapped[float] = mapped_column(Float, nullable=False)


class CompanyFigures(Base):
    """One company's numbers, such as P/E, from the trader's last uploaded file."""

    __tablename__ = "company_figures"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    #: ``[[column, number], ...]`` in the file's order.
    figures: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class StockFilterSettings(Base):
    """A trader's filters, and whether the scan runs by itself every trading day."""

    __tablename__ = "stock_filter_settings"

    user_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class StockDayList(Base):
    """One trading day's list, and how its last scan went."""

    __tablename__ = "stock_day_lists"
    __table_args__ = (UniqueConstraint("user_id", "trade_date", name="uq_stock_day_list"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(String(80), nullable=False)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False)
    #: Null until a scan has completed; a failed attempt never sets it.
    scanned_at: Mapped[datetime | None] = mapped_column(DateTime)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime)
    attempted_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    #: Why the last attempt failed, or null when it worked.
    problem: Mapped[str | None] = mapped_column(String(500))
    checked: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    not_checked: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class StockDayItem(Base):
    """One stock on a day's list, with the values it was listed on."""

    __tablename__ = "stock_day_items"
    __table_args__ = (UniqueConstraint("list_id", "symbol", name="uq_stock_day_item"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    list_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stock_day_lists.id", ondelete="CASCADE"), nullable=False, index=True
    )
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    side: Mapped[str] = mapped_column(String(4), nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    change_pct: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, nullable=False)
    #: The volume it was compared with, and which one: by_time, full_day or off.
    compared_volume: Mapped[float | None] = mapped_column(Float)
    volume_rule: Mapped[str] = mapped_column(String(8), nullable=False)
    market_cap: Mapped[float | None] = mapped_column(Float)
    joined_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    removed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


def init_db() -> None:
    from database.db_init_helper import init_db_with_logging

    init_db_with_logging(Base, engine, "Stock Filter DB", logger)


# --- NSE's daily figures ---------------------------------------------------


def loaded_dates() -> dict[date, int]:
    """Every date dealt with, and how many shares it holds (0: no session that day)."""
    return {
        row.trade_date: row.shares
        for row in db_session.query(NseDailyFile.trade_date, NseDailyFile.shares)
    }


def save_day(
    trade_date: date,
    shares: list[dict[str, Any]],
    loaded_at: datetime,
    price_changes: Iterable[tuple[str, date, str]] = (),
    ranges: Mapping[str, tuple[float, float]] | None = None,
) -> None:
    """Store one day whole. An empty list records that NSE held no session.

    ``ranges`` holds each share's high and low.
    """
    try:
        db_session.query(NseDayRange).filter_by(trade_date=trade_date).delete()
        db_session.query(NseDailyShare).filter_by(trade_date=trade_date).delete()
        db_session.query(NseDailyFile).filter_by(trade_date=trade_date).delete()
        if shares:
            db_session.bulk_insert_mappings(
                NseDailyShare, [{"trade_date": trade_date, **share} for share in shares]
            )
        if ranges:
            db_session.bulk_insert_mappings(
                NseDayRange,
                [
                    {"trade_date": trade_date, "symbol": symbol, "high": high, "low": low}
                    for symbol, (high, low) in ranges.items()
                ],
            )
        # Each file repeats the coming changes, so most are here already.
        for symbol, ex_date, purpose in price_changes:
            db_session.merge(NsePriceChange(symbol=symbol, ex_date=ex_date, purpose=purpose))
        db_session.add(NseDailyFile(trade_date=trade_date, shares=len(shares), loaded_at=loaded_at))
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


def drop_old_days() -> None:
    """Keep the newest ``KEEP_DAYS`` dates."""
    dates = sorted(loaded_dates(), reverse=True)
    if len(dates) <= KEEP_DAYS:
        return
    oldest_kept = dates[KEEP_DAYS - 1]
    try:
        db_session.query(NseDailyShare).filter(NseDailyShare.trade_date < oldest_kept).delete()
        db_session.query(NseDayRange).filter(NseDayRange.trade_date < oldest_kept).delete()
        db_session.query(NseDelivery).filter(NseDelivery.trade_date < oldest_kept).delete()
        db_session.query(NseDailyFile).filter(NseDailyFile.trade_date < oldest_kept).delete()
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


def ranged_dates() -> set[date]:
    """The dates whose highs and lows are stored; days loaded by older versions have none."""
    return {day for (day,) in db_session.query(NseDayRange.trade_date).distinct()}


def ranges_on(trade_date: date) -> dict[str, tuple[float, float]]:
    """Each share's high and low on a date."""
    rows = db_session.query(NseDayRange.symbol, NseDayRange.high, NseDayRange.low)
    return {row.symbol: (row.high, row.low) for row in rows.filter_by(trade_date=trade_date)}


def closes_on(trade_date: date, symbols: Iterable[str]) -> dict[str, float]:
    """The closing prices of some shares on a date, as far as NSE's file of it is loaded."""
    rows = db_session.query(NseDailyShare.symbol, NseDailyShare.close).filter(
        NseDailyShare.trade_date == trade_date, NseDailyShare.symbol.in_(list(symbols))
    )
    return {row.symbol: row.close for row in rows}


def price_changes_between(after: date, until: date) -> set[str]:
    """The shares with a split, bonus or similar after one date, up to and including another."""
    rows = db_session.query(NsePriceChange.symbol).filter(
        NsePriceChange.ex_date > after, NsePriceChange.ex_date <= until
    )
    return {row.symbol for row in rows}


def share_averages(dates: Iterable[date]) -> dict[str, Any]:
    """Each share's average close, volume and traded value over the dates, and its day count."""
    rows = (
        db_session.query(
            NseDailyShare.symbol,
            func.avg(NseDailyShare.close).label("close"),
            func.avg(NseDailyShare.volume).label("volume"),
            func.avg(NseDailyShare.traded_value).label("traded_value"),
            func.count().label("days"),
        )
        .filter(NseDailyShare.trade_date.in_(list(dates)))
        .group_by(NseDailyShare.symbol)
    )
    return {row.symbol: row for row in rows}


def shares_on(trade_date: date) -> list[Any]:
    return (
        db_session.query(
            NseDailyShare.symbol,
            NseDailyShare.name,
            NseDailyShare.previous_close,
            NseDailyShare.open,
            NseDailyShare.close,
            NseDailyShare.volume,
            NseDailyShare.traded_value,
            NseDailyShare.high_52w,
            NseDailyShare.low_52w,
            NseDailyShare.market_cap,
        )
        .filter_by(trade_date=trade_date)
        .order_by(NseDailyShare.symbol)
        .all()
    )


def share_on(trade_date: date, symbol: str) -> NseDailyShare | None:
    return db_session.get(NseDailyShare, (trade_date, symbol))


def price_changes_of(symbol: str) -> list[tuple[date, str]]:
    """A share's splits, bonuses and the like that are known, newest first."""
    rows = db_session.query(NsePriceChange).filter_by(symbol=symbol)
    return [(row.ex_date, row.purpose) for row in rows.order_by(NsePriceChange.ex_date.desc())]


def delivery_dates() -> set[date]:
    return {day for (day,) in db_session.query(NseDelivery.trade_date).distinct()}


def deliveries_on(trade_date: date) -> dict[str, float]:
    """Each share's delivery percentage on a date; empty when that day is not loaded."""
    rows = db_session.query(NseDelivery.symbol, NseDelivery.percent)
    return {row.symbol: row.percent for row in rows.filter_by(trade_date=trade_date)}


def save_deliveries(trade_date: date, percents: Mapping[str, float]) -> None:
    try:
        db_session.query(NseDelivery).filter_by(trade_date=trade_date).delete()
        db_session.bulk_insert_mappings(
            NseDelivery,
            [
                {"trade_date": trade_date, "symbol": symbol, "percent": percent}
                for symbol, percent in percents.items()
            ],
        )
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


def bands_saved_at() -> datetime | None:
    """When the price bands were last saved, or None when they never were."""
    return db_session.query(func.max(NsePriceBand.saved_at)).scalar()


def price_bands() -> dict[str, float | None]:
    return {row.symbol: row.percent for row in db_session.query(NsePriceBand).all()}


def save_bands(bands: Mapping[str, float | None], now: datetime) -> None:
    """Replace every share's price band with today's, in one transaction."""
    try:
        db_session.query(NsePriceBand).delete()
        db_session.bulk_insert_mappings(
            NsePriceBand,
            [
                {"symbol": symbol, "percent": percent, "saved_at": now}
                for symbol, percent in bands.items()
            ],
        )
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


# --- Company figures from the trader's file ----------------------------------


def save_fundamentals(found: Mapping[str, Mapping[str, float]], now: datetime) -> None:
    """Replace every company's figures with a new file's, in one transaction."""
    try:
        db_session.query(CompanyFigures).delete()
        db_session.bulk_insert_mappings(
            CompanyFigures,
            [
                {"symbol": symbol, "figures": list(map(list, values.items())), "uploaded_at": now}
                for symbol, values in found.items()
            ],
        )
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


def fundamentals() -> dict[str, dict[str, float]]:
    rows = db_session.query(CompanyFigures.symbol, CompanyFigures.figures)
    return {row.symbol: dict(row.figures) for row in rows}


def fundamentals_of(symbol: str) -> dict[str, float] | None:
    row = db_session.get(CompanyFigures, symbol)
    return None if row is None else dict(row.figures)


def fundamentals_file() -> tuple[int, datetime] | None:
    """How many companies the uploaded file held and when, or None without one."""
    count, latest = db_session.query(
        func.count(CompanyFigures.symbol), func.max(CompanyFigures.uploaded_at)
    ).one()
    return (count, latest) if count else None


# --- Settings --------------------------------------------------------------


def get_settings(user_id: str) -> tuple[dict[str, Any], bool] | None:
    """The stored filters and whether the daily scan is on, or None when never saved."""
    row = db_session.get(StockFilterSettings, user_id)
    return None if row is None else (row.config, row.enabled is True)


def save_settings(user_id: str, config: Mapping[str, Any], enabled: bool, now: datetime) -> None:
    try:
        db_session.merge(
            StockFilterSettings(
                user_id=user_id, config=dict(config), enabled=enabled, updated_at=now
            )
        )
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


def users_with_daily_scan() -> list[str]:
    return [
        row.user_id for row in db_session.query(StockFilterSettings.user_id).filter_by(enabled=True)
    ]


# --- The day's list --------------------------------------------------------


def _day_row(user_id: str, trade_date: date, now: datetime) -> StockDayList:
    row = db_session.query(StockDayList).filter_by(user_id=user_id, trade_date=trade_date).first()
    if row is None:
        row = StockDayList(
            user_id=user_id, trade_date=trade_date, attempted_at=now, checked=0, not_checked=0
        )
        db_session.add(row)
        db_session.flush()
    return row


def record_failure(user_id: str, trade_date: date, problem: str, now: datetime) -> None:
    """Note why a scan failed. A list already made that day stays as it is."""
    try:
        row = _day_row(user_id, trade_date, now)
        row.attempted_at = now
        row.problem = problem[:500]
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


def save_list(
    user_id: str,
    trade_date: date,
    items: list[dict[str, Any]],
    counts: tuple[int, int],
    now: datetime,
) -> None:
    """Replace the day's list in one transaction, keeping what the trader removed removed."""
    try:
        row = _day_row(user_id, trade_date, now)
        old = db_session.query(StockDayItem).filter_by(list_id=row.id)
        removed = {item.symbol for item in old if item.removed}
        old.delete()
        db_session.bulk_insert_mappings(
            StockDayItem,
            [
                {**item, "list_id": row.id, "joined_at": now, "removed": item["symbol"] in removed}
                for item in items
            ],
        )
        row.scanned_at = row.checked_at = row.attempted_at = now
        row.problem = None
        row.checked, row.not_checked = counts
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


def add_to_list(
    user_id: str,
    trade_date: date,
    items: list[dict[str, Any]],
    counts: tuple[int, int],
    now: datetime,
) -> int:
    """Add stocks that qualified later in the day. Returns how many were new."""
    try:
        row = _day_row(user_id, trade_date, now)
        have = {
            symbol for (symbol,) in db_session.query(StockDayItem.symbol).filter_by(list_id=row.id)
        }
        new = [item for item in items if item["symbol"] not in have]
        db_session.bulk_insert_mappings(
            StockDayItem,
            [{**item, "list_id": row.id, "joined_at": now, "removed": False} for item in new],
        )
        row.checked_at = row.attempted_at = now
        row.problem = None
        row.checked, row.not_checked = counts
        db_session.commit()
        return len(new)
    except Exception:
        db_session.rollback()
        raise


def get_list(user_id: str, trade_date: date) -> dict[str, Any] | None:
    row = db_session.query(StockDayList).filter_by(user_id=user_id, trade_date=trade_date).first()
    if row is None:
        return None
    items = (
        db_session.query(StockDayItem)
        .filter_by(list_id=row.id)
        .order_by(StockDayItem.joined_at, StockDayItem.symbol)
    )
    return {
        "trade_date": row.trade_date,
        "scanned_at": row.scanned_at,
        "checked_at": row.checked_at,
        "attempted_at": row.attempted_at,
        "problem": row.problem,
        "checked": row.checked,
        "not_checked": row.not_checked,
        "stocks": [
            {
                "id": item.id,
                "symbol": item.symbol,
                "name": item.name,
                "side": item.side,
                "price": item.price,
                "change_pct": item.change_pct,
                "volume": item.volume,
                "compared_volume": item.compared_volume,
                "volume_rule": item.volume_rule,
                "market_cap": item.market_cap,
                "joined_at": item.joined_at,
                "removed": item.removed,
            }
            for item in items
        ],
    }


def save_past_list(
    user_id: str,
    trade_date: date,
    items: list[dict[str, Any]],
    counts: tuple[int, int],
    now: datetime,
) -> bool:
    """Store the list worked out afterwards for a day that is over.

    ``items`` say when each stock would have joined. A list made on the day
    itself is what really happened, so it is kept and False comes back.
    """
    try:
        row = _day_row(user_id, trade_date, now)
        if row.scanned_at is not None and row.scanned_at.date() == trade_date:
            db_session.rollback()
            return False
        db_session.query(StockDayItem).filter_by(list_id=row.id).delete()
        db_session.bulk_insert_mappings(
            StockDayItem, [{**item, "list_id": row.id, "removed": False} for item in items]
        )
        row.scanned_at = row.checked_at = row.attempted_at = now
        row.problem = None
        row.checked, row.not_checked = counts
        db_session.commit()
        return True
    except Exception:
        db_session.rollback()
        raise


def listed_between(user_id: str, first: date, last: date) -> dict[date, tuple[int, datetime]]:
    """How many stocks each day's list holds and when it was made, for the days that have one."""
    rows = (
        db_session.query(
            StockDayList.trade_date, StockDayList.scanned_at, func.count(StockDayItem.id)
        )
        .outerjoin(
            StockDayItem,
            (StockDayItem.list_id == StockDayList.id) & StockDayItem.removed.is_(False),
        )
        .filter(
            StockDayList.user_id == user_id,
            StockDayList.trade_date >= first,
            StockDayList.trade_date <= last,
            StockDayList.scanned_at.is_not(None),
        )
        .group_by(StockDayList.id)
    )
    return {day: (count, made) for day, made, count in rows}


def set_removed(user_id: str, item_id: int, removed: bool) -> bool:
    """Take a stock off its list or put it back. False when it is not this trader's."""
    try:
        item = (
            db_session.query(StockDayItem)
            .join(StockDayList, StockDayItem.list_id == StockDayList.id)
            .filter(StockDayItem.id == item_id, StockDayList.user_id == user_id)
            .first()
        )
        if item is None:
            return False
        item.removed = removed
        db_session.commit()
        return True
    except Exception:
        db_session.rollback()
        raise
