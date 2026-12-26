"""upgrade/migrate_sandbox_average_precision.py widens only what a server database holds narrow."""

import importlib
from types import SimpleNamespace

import pytest
from sqlalchemy import NUMERIC, create_engine


@pytest.fixture
def migration(monkeypatch):
    monkeypatch.syspath_prepend("upgrade")
    return importlib.import_module("migrate_sandbox_average_precision")


def test_sqlite_needs_no_change(migration):
    assert migration.tables_to_widen(create_engine("sqlite:///:memory:")) == []


@pytest.mark.parametrize("scale,expected", [(2, ["sandbox_positions"]), (8, [])])
def test_a_server_database_is_widened_once(migration, monkeypatch, scale, expected):
    inspector = SimpleNamespace(
        get_table_names=lambda: ["sandbox_positions"],
        get_columns=lambda _table: [{"name": "average_price", "type": NUMERIC(20, scale)}],
    )
    monkeypatch.setattr(migration, "inspect", lambda _engine: inspector)
    engine = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    assert migration.tables_to_widen(engine) == expected
