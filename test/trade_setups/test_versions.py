"""Every version of a strategy is kept, with what each one made."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from flask import Flask
from flask.testing import FlaskClient

from blueprints.trade_setups import trade_setups_bp
from database import trade_desk_db
from database import trade_setups_db as store
from limiter import limiter
from services.trade_setups import outcomes
from services.trade_setups.settings import complete, parse_setup, starting_setup

USER = "me"
AT = datetime(2026, 12, 21, 9, 0)
MODULES = (store, trade_desk_db)


@pytest.fixture(autouse=True)
def empty_tables():
    for module in MODULES:
        module.Base.metadata.create_all(module.engine)
        for table in reversed(module.Base.metadata.sorted_tables):
            module.db_session.execute(table.delete())
        module.db_session.commit()
    outcomes._short.cache_clear()
    yield
    for module in MODULES:
        module.db_session.remove()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> FlaskClient:
    monkeypatch.setattr("utils.session.is_session_valid", lambda: True)
    app = Flask(__name__)
    app.secret_key = "test"
    limiter.init_app(app)
    app.register_blueprint(trade_setups_bp)
    made = app.test_client()
    with made.session_transaction() as session:
        session["user"] = USER
    return made


def config(risk: int) -> dict[str, Any]:
    setup = starting_setup()
    setup["quantity"]["risk"] = risk
    return parse_setup(setup)


def save(risk: int, day: int = 0, setup_id: int | None = None, name: str = "First") -> int:
    at = AT + timedelta(days=day)
    saved = store.save_setup(USER, "stock", name, config(risk), at, setup_id=setup_id)
    assert saved is not None
    return saved


def risks(setup_id: int) -> list[int]:
    setup = store.get_setup(USER, setup_id)
    assert setup is not None
    return [row["config"]["quantity"]["risk"] for row in store.list_versions(setup)]


def test_each_change_is_kept_the_newest_first() -> None:
    setup_id = save(500)
    save(700, 1, setup_id)
    save(900, 2, setup_id)
    assert risks(setup_id) == [900, 700, 500]


def test_a_save_that_changes_no_setting_adds_no_version() -> None:
    setup_id = save(500)
    save(500, 1, setup_id, name="Renamed")
    assert risks(setup_id) == [500]


def test_settings_saved_before_versions_were_kept_are_not_lost() -> None:
    setup_id = save(500)
    store.db_session.query(store.SetupVersion).delete()
    store.db_session.commit()
    # Never changed since: the one it was saved with.
    assert risks(setup_id) == [500]
    save(700, 1, setup_id)
    setup = store.get_setup(USER, setup_id)
    assert setup is not None
    kept = [
        (row["config"]["quantity"]["risk"], row["saved_at"]) for row in store.list_versions(setup)
    ]
    assert kept == [(700, AT + timedelta(days=1)), (500, AT)]


def test_only_the_newest_versions_are_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "KEEP_VERSIONS", 3)
    setup_id, other = save(500), save(100, name="Second")
    for day in range(1, 5):
        save(500 + day, day, setup_id)
    assert risks(setup_id) == [504, 503, 502]
    assert risks(other) == [100]


def test_a_name_that_is_taken_keeps_no_version() -> None:
    save(500)
    second = save(100, name="Second")
    assert store.save_setup(USER, "stock", "First", config(200), AT, setup_id=second) is None
    assert risks(second) == [100]


def test_a_deleted_strategy_takes_its_versions_with_it() -> None:
    setup_id, other = save(500), save(100, name="Second")
    save(700, 1, setup_id)
    assert store.delete_setup(USER, setup_id)
    left = [row.setup_id for row in store.db_session.query(store.SetupVersion)]
    assert left == [other]


# --- What each version made --------------------------------------------------------


def tested(risk: int, net: float, minute: int, **request: Any) -> int:
    at = AT + timedelta(days=5, minutes=minute)
    asked = {"setups": [{"name": "Any name", "config": config(risk)}], **request}
    test_id = store.begin_test(USER, asked, at)
    assert test_id is not None
    whole = {
        "trades": 2,
        "wins": 1,
        "win_rate": 50.0,
        "net": net,
        "charges": 10.0,
        "profit_factor": None,
        "largest_fall": 0.0,
    }
    result = {
        "from": "2026-12-14",
        "to": "2026-12-18",
        "days": 5,
        "stocks": 1,
        "setups": [{"name": "Any name", "all": whole, "days": [], "trades": []}],
    }
    store.finish_test(test_id, "done", at, result=result)
    return test_id


def traded(setup_id: int, mode: str, *trades: tuple[datetime, float]) -> None:
    run_id = trade_desk_db.start_run(
        {
            "user_id": USER,
            "kind": "stock",
            "setup_id": setup_id,
            "name": "First",
            "mode": mode,
            "broker": "",
            "state": {},
            "started_at": AT,
        }
    )
    for at, gross in trades:
        trade_desk_db.db_session.add(
            trade_desk_db.DeskTrade(
                user_id=USER,
                run_id=run_id,
                mode=mode,
                symbol="AAA",
                exchange="NSE",
                signal_symbol="AAA",
                signal_exchange="NSE",
                side="buy",
                action="BUY",
                product="MIS",
                status="closed",
                quantity=10,
                gross=gross,
                charges=10.0,
                config={},
                created_at=at,
                opened_at=at,
                # Closed after the next version was saved.
                closed_at=at + timedelta(days=9),
            )
        )
    trade_desk_db.db_session.commit()


def versions(client: FlaskClient, setup_id: int) -> list[dict[str, Any]]:
    return client.get(f"/trade-setups/api/setups/{setup_id}/versions").get_json()["data"]


def test_each_version_shows_the_newest_test_of_exactly_its_settings(client: FlaskClient) -> None:
    setup_id = save(500)
    save(700, 1, setup_id)
    tested(500, 40.0, 0)
    newest = tested(500, 60.0, 1)
    # Looked at one day closely, which is not a record.
    tested(700, 99.0, 2, replay=True)
    now, before = versions(client, setup_id)
    assert now["test"] is None
    assert (before["test"]["id"], before["test"]["net"], before["test"]["days"]) == (newest, 60, 5)
    assert before["config"] == complete(config(500), "stock")
    assert before["saved_at"].startswith("2026-12-21T09:00:00")


def test_a_trade_belongs_to_the_version_in_use_when_it_was_asked_for(client: FlaskClient) -> None:
    setup_id = save(500)
    save(700, 1, setup_id)
    change = AT + timedelta(days=1)
    traded(
        setup_id,
        "sandbox",
        (change - timedelta(minutes=1), 110.0),
        (change, -40.0),
        (change + timedelta(hours=1), 60.0),
    )
    traded(setup_id, "live", (change, 30.0))
    now, before = versions(client, setup_id)
    assert now["sandbox"] == {"trades": 2, "wins": 1, "net": 0}
    assert now["live"] == {"trades": 1, "wins": 1, "net": 20}
    assert before["sandbox"] == {"trades": 1, "wins": 1, "net": 100}
    assert before["live"] is None


def test_trades_from_before_the_oldest_version_kept_are_left_out(client: FlaskClient) -> None:
    setup_id = save(500, 1)
    traded(setup_id, "sandbox", (AT, 110.0))
    (only,) = versions(client, setup_id)
    assert only["sandbox"] is None


def test_a_strategy_that_is_gone_has_no_history(client: FlaskClient) -> None:
    reply = client.get("/trade-setups/api/setups/99/versions")
    assert (reply.status_code, reply.get_json()["message"]) == (
        404,
        "That strategy is no longer saved. Reload the page.",
    )
