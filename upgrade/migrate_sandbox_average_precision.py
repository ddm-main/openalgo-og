#!/usr/bin/env python3
"""
Migration: Sandbox average prices keep eight decimals

The average price of a Sandbox position or holding was kept to the paisa, so
after adding to a position its open P&L was off by up to half a paisa a unit.
The two average_price columns now keep eight decimals.

SQLite does not hold a column to its declared scale and the app already wrote
the full value, so nothing changes there. PostgreSQL does, so the two columns
are widened. A value already rounded stays as it is: the lost digits cannot be
worked out from the row.

This migration is idempotent - safe to run multiple times.

Usage:
    cd upgrade
    uv run migrate_sandbox_average_precision.py           # Apply migration
    uv run migrate_sandbox_average_precision.py --status  # Check without changing anything
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import _pragmas  # noqa: F401,E402  # registers the app's SQLite pragmas on import
from migrate_sandbox_charges import get_database_url  # noqa: E402
from sqlalchemy import create_engine, inspect, text  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402

from utils.logging import get_logger  # noqa: E402

logger = get_logger(__name__)

SCALE = 8
WIDEN = {
    "sandbox_positions": text(
        "ALTER TABLE sandbox_positions ALTER COLUMN average_price TYPE NUMERIC(20, 8)"
    ),
    "sandbox_holdings": text(
        "ALTER TABLE sandbox_holdings ALTER COLUMN average_price TYPE NUMERIC(20, 8)"
    ),
}


def tables_to_widen(engine: Engine) -> list[str]:
    """The tables whose average price is still held to fewer decimals."""
    if engine.dialect.name == "sqlite":
        return []
    inspector = inspect(engine)
    present = set(inspector.get_table_names())
    narrow = []
    for table in WIDEN:
        if table not in present:
            continue
        for column in inspector.get_columns(table):
            scale = getattr(column["type"], "scale", None)
            if column["name"] == "average_price" and scale is not None and scale < SCALE:
                narrow.append(table)
    return narrow


def main() -> int:
    parser = argparse.ArgumentParser(description="Sandbox average price precision")
    parser.add_argument("--status", action="store_true", help="check without changing anything")
    status_only = parser.parse_args().status
    engine = create_engine(get_database_url())
    try:
        tables = tables_to_widen(engine)
        if not tables:
            logger.info("Sandbox average prices already keep every decimal")
            return 0
        if status_only:
            logger.info("Average price to widen in: %s", ", ".join(tables))
            return 0
        with engine.begin() as connection:
            for table in tables:
                connection.execute(WIDEN[table])
        logger.info("Sandbox average prices widened in: %s", ", ".join(tables))
        return 0
    except Exception:
        logger.exception("Could not widen the Sandbox average prices")
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
