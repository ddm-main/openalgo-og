#!/usr/bin/env python3
"""
Migration: Saved price history

Adds saved_price_history to the main database: the past candles a broker has
already sent, so charts, option tools and scans do not download them again.

The table is new and fills as candles are asked for, so there is nothing to
backfill. The app creates it at startup too; until it exists every candle is
downloaded, as before.

This migration is idempotent - safe to run multiple times.

Usage:
    cd upgrade
    uv run migrate_price_history.py           # Apply migration
    uv run migrate_price_history.py --status  # Check status without changing anything
"""

import argparse
import os
import sys

UPGRADE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, UPGRADE_DIR)
sys.path.insert(0, os.path.dirname(UPGRADE_DIR))
# Importing it also registers the app's SQLite pragmas on this process's engines.
from migrate_stock_filter import get_database_url, sqlite_file  # noqa: E402 - needs the paths above

TABLE = "saved_price_history"


def main() -> int:
    """Entry point.

    Returns:
        int: 0 on success, 1 on failure.
    """
    parser = argparse.ArgumentParser(description="Add the saved price history table")
    parser.add_argument(
        "--status", action="store_true", help="Report what would change without changing it"
    )
    args = parser.parse_args()

    db_url = get_database_url()
    path = sqlite_file(db_url)
    if path is not None and not os.path.exists(path):
        # Connecting would create an empty file; the app creates the table on
        # its first start.
        print("No database yet. The app creates this table on first start.")
        return 0

    # The database modules build their engines from DATABASE_URL at import.
    os.environ["DATABASE_URL"] = db_url
    from sqlalchemy import inspect

    from database.engine_factory import create_db_engine

    engine = create_db_engine(db_url)
    try:
        present = inspect(engine).has_table(TABLE)
        if args.status:
            print(f"  {TABLE}: {'present' if present else 'missing, would be created'}")
            return 0
        if present:
            print(f"  [SKIP] {TABLE} already exists")
            return 0
        # The schema has one source: the model the app itself uses.
        from database.price_history_db import Base

        Base.metadata.create_all(engine)
        print(f"  [OK] Created {TABLE}")
        return 0
    except Exception as exc:  # noqa: BLE001 - a script's last boundary; it reports and exits 1
        print(f"  [FAIL] Could not create {TABLE}: {type(exc).__name__}: {exc}")
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
