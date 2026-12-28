"""Storage for the day's stock list: NSE's daily figures, the filters, and each day's list.

A day's figures and the note that the day is loaded are written in one
transaction, so a day is either complete or absent.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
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
    inspect,
    select,
    text,
    update,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, scoped_session, sessionmaker

from database.engine_factory import create_db_engine
from utils.logging import get_logger

logger = get_logger(__name__)

engine = create_db_engine()
db_session = scoped_session(sessionmaker(autocommit=False, autoflush=False, bind=engine))


class Base(DeclarativeBase):
    """The tables of this module."""


#: Loaded days kept. A past test covers up to 60, and filters look back 60 more.
KEEP_DAYS = 140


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


class _FilterSettings:
    """A trader's filters, and whether the list is made by itself every trading day."""

    user_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class StockFilterSettings(_FilterSettings, Base):
    """The filters of the intraday list."""

    __tablename__ = "stock_filter_settings"


class SwingFilterSettings(_FilterSettings, Base):
    """The filters of the list of stocks to keep for days."""

    __tablename__ = "swing_filter_settings"


class _DayList:
    """One trading day's list, and how its last scan went."""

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


class StockDayList(_DayList, Base):
    """A day's list for intraday trades."""

    __tablename__ = "stock_day_lists"
    __table_args__ = (UniqueConstraint("user_id", "trade_date", name="uq_stock_day_list"),)


class SwingDayList(_DayList, Base):
    """A day's list for trades kept for days, from the closing prices of the day before."""

    __tablename__ = "swing_day_lists"
    __table_args__ = (UniqueConstraint("user_id", "trade_date", name="uq_swing_day_list"),)


class _DayItem:
    """One stock on a day's list, with the values it was listed on."""

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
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


class StockDayItem(_DayItem, Base):
    """A stock on an intraday list."""

    __tablename__ = "stock_day_items"
    __table_args__ = (UniqueConstraint("list_id", "symbol", name="uq_stock_day_item"),)

    list_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stock_day_lists.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: When an update of the list took it off because it no longer passed the filters, or null.
    #: It stays set when the trader puts the stock back, so the next update leaves it there.
    removed_at: Mapped[datetime | None] = mapped_column(DateTime)


class SwingDayItem(_DayItem, Base):
    """A stock on a swing list."""

    __tablename__ = "swing_day_items"
    __table_args__ = (UniqueConstraint("list_id", "symbol", name="uq_swing_day_item"),)

    list_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("swing_day_lists.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: How far it had moved over the days of the Trend filter, or null when that filter is off.
    trend_pct: Mapped[float | None] = mapped_column(Float)
    #: When today's price took it off the list, or null. It comes back when the price recovers. It
    #: stays set when the trader puts the stock back, so a later check leaves it there.
    removed_at: Mapped[datetime | None] = mapped_column(DateTime)


@dataclass(frozen=True, slots=True)
class _Tables:
    """Where one kind of list is kept."""

    settings: type[StockFilterSettings] | type[SwingFilterSettings]
    lists: type[StockDayList] | type[SwingDayList]
    items: type[StockDayItem] | type[SwingDayItem]


_TABLES: dict[str, _Tables] = {
    "stock": _Tables(StockFilterSettings, StockDayList, StockDayItem),
    "swing": _Tables(SwingFilterSettings, SwingDayList, SwingDayItem),
}


def init_db() -> None:
    from database.db_init_helper import init_db_with_logging

    init_db_with_logging(Base, engine, "Stock Filter DB", logger)
    ensure_hourly_updates()
    ensure_swing_checks()


def needs_swing_checks(target_engine: Engine | None = None) -> bool:
    """Whether the swing lists were made before they were held to today's prices."""
    inspector = inspect(target_engine or engine)
    table = SwingDayItem.__tablename__
    return table in inspector.get_table_names() and "removed_at" not in {
        column["name"] for column in inspector.get_columns(table)
    }


def ensure_swing_checks(target_engine: Engine | None = None) -> bool:
    """Add ``swing_day_items.removed_at``. Run at startup and by upgrade/migrate_stock_filter.py.

    A stock already off a list was taken off by the trader, which is what null means.

    Returns:
        Whether anything was changed.
    """
    target_engine = target_engine or engine
    if not needs_swing_checks(target_engine):
        return False
    with target_engine.begin() as conn:
        conn.execute(text("ALTER TABLE swing_day_items ADD COLUMN removed_at DATETIME"))
    return True


#: How often the list was updated before it was every hour, in minutes.
_OLD_UPDATE_MINUTES = 15
_UPDATE_MINUTES = 60


def needs_hourly_updates(target_engine: Engine | None = None) -> bool:
    """Whether the lists were made before an update could take a stock off."""
    inspector = inspect(target_engine or engine)
    table = StockDayItem.__tablename__
    return table in inspector.get_table_names() and "removed_at" not in {
        column["name"] for column in inspector.get_columns(table)
    }


def ensure_hourly_updates(target_engine: Engine | None = None) -> bool:
    """Add ``removed_at``, and update the list every hour where it still was every 15 minutes.

    Run at startup and by upgrade/migrate_stock_filter.py. The saved filters are
    changed only together with the column, so a trader who chooses 15 minutes
    later keeps them.

    Returns:
        Whether anything was changed.
    """
    target_engine = target_engine or engine
    if not needs_hourly_updates(target_engine):
        return False
    settings = StockFilterSettings.__table__
    with target_engine.begin() as conn:
        for user_id, config in conn.execute(select(settings.c.user_id, settings.c.config)).all():
            if config.get("recheck_minutes") == _OLD_UPDATE_MINUTES:
                conn.execute(
                    update(settings)
                    .where(settings.c.user_id == user_id)
                    .values(config={**config, "recheck_minutes": _UPDATE_MINUTES})
                )
        conn.execute(text("ALTER TABLE stock_day_items ADD COLUMN removed_at DATETIME"))
    return True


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


def closes_on(trade_date: date, symbols: Iterable[str] | None = None) -> dict[str, float]:
    """The closing prices of some shares on a date, or of all, as far as NSE's file is loaded."""
    rows = db_session.query(NseDailyShare.symbol, NseDailyShare.close).filter(
        NseDailyShare.trade_date == trade_date
    )
    if symbols is not None:
        rows = rows.filter(NseDailyShare.symbol.in_(list(symbols)))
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


def get_settings(user_id: str, kind: str = "stock") -> tuple[dict[str, Any], bool] | None:
    """The stored filters and whether the daily list is on, or None when never saved."""
    row = db_session.get(_TABLES[kind].settings, user_id)
    return None if row is None else (row.config, row.enabled is True)


def save_settings(
    user_id: str, config: Mapping[str, Any], enabled: bool, now: datetime, kind: str = "stock"
) -> None:
    table = _TABLES[kind].settings
    try:
        db_session.merge(
            table(user_id=user_id, config=dict(config), enabled=enabled, updated_at=now)
        )
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


def save_both_settings(
    user_id: str, configs: Mapping[str, Mapping[str, Any]], enabled: bool, now: datetime
) -> None:
    """Save the filters of both lists, and whether they are made every day, together."""
    try:
        for kind, config in configs.items():
            table = _TABLES[kind].settings
            db_session.merge(
                table(user_id=user_id, config=dict(config), enabled=enabled, updated_at=now)
            )
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


def users_with_daily_lists() -> list[str]:
    """The traders whose lists are made every trading day. One switch turns both lists on."""
    return sorted(
        {
            user_id
            for tables in _TABLES.values()
            for (user_id,) in db_session.query(tables.settings.user_id).filter_by(enabled=True)
        }
    )


def makes_daily_lists(user_id: str) -> bool:
    return any(
        db_session.query(tables.settings.user_id).filter_by(user_id=user_id, enabled=True).first()
        for tables in _TABLES.values()
    )


# --- The day's list --------------------------------------------------------


def _day_row(
    user_id: str, trade_date: date, now: datetime, kind: str
) -> StockDayList | SwingDayList:
    table = _TABLES[kind].lists
    row = db_session.query(table).filter_by(user_id=user_id, trade_date=trade_date).first()
    if row is None:
        row = table(
            user_id=user_id, trade_date=trade_date, attempted_at=now, checked=0, not_checked=0
        )
        db_session.add(row)
        db_session.flush()
    return row


def record_failure(
    user_id: str, trade_date: date, problem: str, now: datetime, kind: str = "stock"
) -> None:
    """Note why a scan failed. A list already made that day stays as it is."""
    try:
        row = _day_row(user_id, trade_date, now, kind)
        row.attempted_at = now
        row.problem = problem[:500]
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


def save_list(  # noqa: PLR0913 - a day's list is these values
    user_id: str,
    trade_date: date,
    items: list[dict[str, Any]],
    counts: tuple[int, int],
    now: datetime,
    kind: str = "stock",
    keep: Collection[str] = (),
) -> None:
    """Replace the day's list in one transaction, keeping what the trader removed removed.

    The stocks in ``keep`` stay as they are, whether or not they are in ``items``.
    One that was on the list keeps the time it joined.
    """
    table = _TABLES[kind].items
    try:
        row = _day_row(user_id, trade_date, now, kind)
        old = db_session.query(table).filter_by(list_id=row.id).all()
        kept = {item.symbol for item in old if item.symbol in keep}
        # One an update took off is judged afresh, because the trader asked for a new list.
        removed = {item.symbol for item in old if item.removed and item.removed_at is None}
        joined = {item.symbol: item.joined_at for item in old if not item.removed}
        db_session.query(table).filter(table.list_id == row.id, table.symbol.not_in(kept)).delete(
            synchronize_session=False
        )
        db_session.bulk_insert_mappings(
            table,
            [
                {
                    **item,
                    "list_id": row.id,
                    "joined_at": joined.get(item["symbol"], now),
                    "removed": item["symbol"] in removed,
                }
                for item in items
                if item["symbol"] not in kept
            ],
        )
        row.scanned_at = row.checked_at = row.attempted_at = now
        if kind == "swing":
            row.checked_at = _not_checked(trade_date)
        row.problem = None
        row.checked, row.not_checked = counts
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


def _not_checked(trade_date: date) -> datetime:
    """The checking time of a swing list no live price has been held to yet: before the day began."""
    return datetime.combine(trade_date, datetime.min.time())


def is_checked(found: Mapping[str, Any]) -> bool:
    """Whether a swing list has been held to its own day's prices."""
    at = found["checked_at"]
    return at is not None and at > _not_checked(found["trade_date"])


def check_swing_list(  # noqa: PLR0913 - a check is these values
    user_id: str,
    trade_date: date,
    falling: Collection[str],
    moves: Mapping[str, tuple[float, float]],
    traded: Collection[str],
    now: datetime,
) -> None:
    """Take falling stocks off the day's swing list, and put back those that have recovered.

    Args:
        user_id: The trader.
        trade_date: The day.
        falling: Stocks whose price no longer agrees.
        moves: The price and the day's change in percent of every stock that has a price. The
            first check of a day replaces the closing figures each stock was listed with.
        traded: Stocks with a trade today, open or closed, which stay.
        now: When.
    """
    try:
        row = _day_row(user_id, trade_date, now, "swing")
        first = row.checked_at is None or row.checked_at <= _not_checked(trade_date)
        for item in db_session.query(SwingDayItem).filter_by(list_id=row.id):
            if first and item.symbol in moves:
                item.price, item.change_pct = moves[item.symbol]
            # A check sets both or neither. Only the trader leaves one without the other.
            by_trader = item.removed == (item.removed_at is None)
            if by_trader or item.symbol not in moves:
                continue
            off = item.symbol in falling and item.symbol not in traded
            if off != item.removed:
                item.removed, item.removed_at = off, now if off else None
        row.checked_at = row.attempted_at = now
        row.problem = None
        db_session.commit()
    except Exception:
        db_session.rollback()
        raise


def update_list(  # noqa: PLR0913 - a day's list is these values
    user_id: str,
    trade_date: date,
    items: list[dict[str, Any]],
    failed: Collection[str],
    traded: Collection[str],
    counts: tuple[int, int],
    now: datetime,
) -> tuple[int, int]:
    """Add the stocks that qualify now and take off those that no longer do.

    One that was taken off, by the trader or by an update, does not come back
    that day. One with a trade today stays, and so does one the trader put back.

    Args:
        user_id: The trader.
        trade_date: The day.
        items: The stocks that qualify.
        failed: Listed stocks that were checked and no longer qualify.
        traded: Stocks with a trade today, open or closed.
        counts: How many stocks were checked, and how many could not be.
        now: When.

    Returns:
        How many were added and how many were taken off.
    """
    try:
        row = _day_row(user_id, trade_date, now, "stock")
        listed = db_session.query(StockDayItem).filter_by(list_id=row.id).all()
        dropped = 0
        for item in listed:
            if item.symbol in traded:
                # A trade can open while the stocks are being checked.
                item.removed = item.removed and item.removed_at is None
            elif item.symbol in failed and not item.removed and item.removed_at is None:
                item.removed, item.removed_at = True, now
                dropped += 1
        have = {item.symbol for item in listed}
        new = [item for item in items if item["symbol"] not in have]
        db_session.flush()
        db_session.bulk_insert_mappings(
            StockDayItem,
            [{**item, "list_id": row.id, "joined_at": now, "removed": False} for item in new],
        )
        row.checked_at = row.attempted_at = now
        row.problem = None
        row.checked, row.not_checked = counts
        db_session.commit()
        return len(new), dropped
    except Exception:
        db_session.rollback()
        raise


def get_list(user_id: str, trade_date: date, kind: str = "stock") -> dict[str, Any] | None:
    """A day's list, in the order its stocks are watched.

    A swing list, made in one go, keeps its order: the strongest trend first. An
    intraday one goes by scan, and within a scan the largest move first.
    """
    lists, table = _TABLES[kind].lists, _TABLES[kind].items
    row = db_session.query(lists).filter_by(user_id=user_id, trade_date=trade_date).first()
    if row is None:
        return None
    last = (table.id,) if kind == "swing" else (func.abs(table.change_pct).desc(), table.symbol)
    items = db_session.query(table).filter_by(list_id=row.id).order_by(table.joined_at, *last)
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
                "removed_at": item.removed_at,
                "trend_pct": item.trend_pct if isinstance(item, SwingDayItem) else None,
            }
            for item in items
        ],
    }


def save_past_list(  # noqa: PLR0913 - a day's list is these values
    user_id: str,
    trade_date: date,
    items: list[dict[str, Any]],
    counts: tuple[int, int],
    now: datetime,
    kind: str = "stock",
) -> bool:
    """Store the list worked out afterwards for a day that is over.

    ``items`` say when each stock would have joined and been taken off. A list made on the day
    itself is what really happened, so it is kept and False comes back.
    """
    table = _TABLES[kind].items
    try:
        row = _day_row(user_id, trade_date, now, kind)
        if row.scanned_at is not None and row.scanned_at.date() == trade_date:
            db_session.rollback()
            return False
        db_session.query(table).filter_by(list_id=row.id).delete()
        db_session.bulk_insert_mappings(
            table, [{"removed": False, **item, "list_id": row.id} for item in items]
        )
        row.scanned_at = row.checked_at = row.attempted_at = now
        row.problem = None
        row.checked, row.not_checked = counts
        db_session.commit()
        return True
    except Exception:
        db_session.rollback()
        raise


def listed_between(user_id: str, first: date, last: date) -> dict[date, int]:
    """How many stocks each day lists, a stock on both lists once, for the days that have a list."""
    found: dict[date, set[str]] = {}
    for tables in _TABLES.values():
        lists, items = tables.lists, tables.items
        rows = (
            db_session.query(lists.trade_date, items.symbol)
            .outerjoin(items, (items.list_id == lists.id) & items.removed.is_(False))
            .filter(
                lists.user_id == user_id,
                lists.trade_date >= first,
                lists.trade_date <= last,
                lists.scanned_at.is_not(None),
            )
        )
        for day, symbol in rows:
            found.setdefault(day, set()).update(() if symbol is None else (symbol,))
    return {day: len(symbols) for day, symbols in found.items()}


def set_removed(user_id: str, trade_date: date, symbol: str, removed: bool) -> bool:
    """Take a stock off a day's lists or put it back. False when no list of the day has it."""
    try:
        found = [
            item
            for tables in _TABLES.values()
            for item in db_session.query(tables.items)
            .join(tables.lists, tables.items.list_id == tables.lists.id)
            .filter(
                tables.items.symbol == symbol,
                tables.lists.user_id == user_id,
                tables.lists.trade_date == trade_date,
            )
        ]
        for item in found:
            item.removed = removed
            if removed:
                # Off because the trader said so, whatever an update had said before.
                item.removed_at = None
        db_session.commit()
        return bool(found)
    except Exception:
        db_session.rollback()
        raise
