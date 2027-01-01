#!/usr/bin/env python3
"""
Migration: Stock Trading

Adds the tables behind the Stock Trading and Option Trading pages to the main
database:

- NSE's daily figures: nse_daily_files, nse_daily_shares, nse_price_changes,
  nse_day_ranges, nse_price_bands, nse_deliveries, nse_option_days
- company figures from an uploaded file: company_figures
- the filters and each day's list, for intraday (stock_filter_settings,
  stock_day_lists, stock_day_items) and for swing (swing_filter_settings,
  swing_day_lists, swing_day_items)
- strategies with their versions and past tests: trade_setups,
  trade_setup_versions, trade_tests, trade_test_candles
- the strategies that are running: desk_runs, desk_trades, desk_orders,
  desk_events, desk_settings, desk_overrides, desk_reviews, desk_days,
  desk_rounds, desk_opinions, desk_opinion_results

On an install that already has the lists, it adds stock_day_items.removed_at,
which says when an update took a stock off, and changes saved filters that still
update the list every 15 minutes to every hour. The filters are changed only
together with that column, so a later choice of 15 minutes is kept. It also adds
swing_day_items.removed_at, which says when today's price took a swing stock off.

The tables are new, so there is nothing else to backfill. The app creates them at
startup too; this script reaches installs that upgrade before restarting, and
adds whichever tables an install that ran an earlier version of it still lacks.

This migration is idempotent - safe to run multiple times.

Usage:
    cd upgrade
    uv run migrate_stock_filter.py           # Apply migration
    uv run migrate_stock_filter.py --status  # Check status without changing anything
"""

import argparse
import os
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, PROJECT_ROOT)
# Register the app's SQLite pragmas on this process's engines, so a migration
# waits the same 15s for a write lock the running app does instead of the
# sqlite3 default of 5s (GitHub issue #1726).
import _pragmas  # noqa: F401,E402

TABLES = (
    "nse_daily_files",
    "nse_daily_shares",
    "nse_price_changes",
    "nse_day_ranges",
    "nse_price_bands",
    "nse_deliveries",
    "company_figures",
    "stock_filter_settings",
    "stock_day_lists",
    "stock_day_items",
    "swing_filter_settings",
    "swing_day_lists",
    "swing_day_items",
    "trade_setups",
    "trade_setup_versions",
    "trade_tests",
    "trade_test_candles",
    "nse_option_days",
    "desk_runs",
    "desk_trades",
    "desk_orders",
    "desk_events",
    "desk_settings",
    "desk_overrides",
    "desk_reviews",
    "desk_days",
    "desk_rounds",
    "desk_opinions",
    "desk_opinion_results",
)


def resolve_sqlite_path(db_url: str) -> str:
    """Make a relative sqlite:/// path absolute against the project root.

    The documented invocation runs from upgrade/, and DATABASE_URL is relative
    by default ("sqlite:///db/openalgo.db"). Left relative it would point at
    upgrade/db/openalgo.db, which SQLAlchemy creates empty on connect, and the
    migration would report success against a database the app never opens.

    Args:
        db_url: The database URL.

    Returns:
        str: The URL with any relative SQLite path made absolute.
    """
    prefix = "sqlite:///"
    if not db_url.startswith(prefix):
        return db_url
    path = db_url[len(prefix) :]
    if not path or path == ":memory:" or os.path.isabs(path):
        return db_url
    return prefix + os.path.join(PROJECT_ROOT, path)


def get_database_url() -> str:
    """The database this instance uses.

    Returns:
        str: The SQLAlchemy URL.
    """
    from dotenv import load_dotenv

    load_dotenv(os.path.join(PROJECT_ROOT, ".env"))
    return resolve_sqlite_path(os.getenv("DATABASE_URL", "sqlite:///db/openalgo.db"))


def sqlite_file(db_url: str) -> str | None:
    """The file a sqlite URL points at, or None for any other backend.

    Args:
        db_url: The database URL.

    Returns:
        str | None: The file path.
    """
    prefix = "sqlite:///"
    if not db_url.startswith(prefix):
        return None
    path = db_url[len(prefix) :]
    return path if path and path != ":memory:" else None


def missing_tables(engine: "Engine") -> list[str]:
    """The tables that are not in the database yet."""
    from sqlalchemy import inspect

    present = set(inspect(engine).get_table_names())
    return [table for table in TABLES if table not in present]


def show_status(missing: list[str], *, hourly: bool, checks: bool, hiding: bool) -> None:
    """Print what the migration would change, changing nothing."""
    print("Stock Trading tables")
    print("-" * 62)
    for table in TABLES:
        print(f"  {table:<24} {'missing' if table in missing else 'present'}")
    if missing:
        print(f"Would create {len(missing)} table(s).")
    if hourly:
        print("Would add stock_day_items.removed_at and update lists every hour.")
    if checks:
        print("Would add swing_day_items.removed_at.")
    if hiding:
        print("Would add trade_setups.hidden.")
    if not (missing or hourly or checks or hiding):
        print("Nothing to change.")


def main() -> int:
    """Entry point.

    Returns:
        int: 0 on success, 1 on failure.
    """
    parser = argparse.ArgumentParser(description="Add the Stock Trading tables")
    parser.add_argument(
        "--status", action="store_true", help="Report what would change without changing it"
    )
    args = parser.parse_args()

    db_url = get_database_url()
    path = sqlite_file(db_url)
    if path is not None and not os.path.exists(path):
        # Connecting would create an empty file; the app creates the tables on
        # its first start.
        print("No database yet. The app creates these tables on first start.")
        return 0

    # The database modules build their engines from DATABASE_URL at import.
    os.environ["DATABASE_URL"] = db_url
    from database.engine_factory import create_db_engine

    engine = create_db_engine(db_url)
    try:
        from database import stock_filter_db, trade_desk_db, trade_setups_db

        missing = missing_tables(engine)
        hourly = stock_filter_db.needs_hourly_updates(engine)
        checks = stock_filter_db.needs_swing_checks(engine)
        hiding = trade_setups_db.needs_hiding(engine)
        if args.status:
            show_status(missing, hourly=hourly, checks=checks, hiding=hiding)
            return 0

        print("=" * 62)
        print("Migration: Stock Trading")
        print("=" * 62)
        if stock_filter_db.ensure_hourly_updates(engine):
            print("  [OK] The intraday list is updated every hour")
        if stock_filter_db.ensure_swing_checks(engine):
            print("  [OK] Swing stocks are held to the day's prices")
        if trade_setups_db.ensure_hiding(engine):
            print("  [OK] A strategy can be hidden")
        if not missing:
            print("  [SKIP] The tables already exist")
            return 0
        # The schema has one source: the models the app itself uses.
        stock_filter_db.Base.metadata.create_all(engine)
        trade_setups_db.Base.metadata.create_all(engine)
        trade_desk_db.Base.metadata.create_all(engine)
        left = missing_tables(engine)
        if left:
            print(f"  [FAIL] Could not create {', '.join(left)}")
            return 1
        print(f"  [OK] Created {', '.join(missing)}")
        print("-" * 62)
        print("Migration complete.")
        return 0
    except Exception as exc:  # noqa: BLE001 - a script's last boundary; it reports and exits 1
        print(f"  [FAIL] Could not create the tables: {type(exc).__name__}: {exc}")
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
