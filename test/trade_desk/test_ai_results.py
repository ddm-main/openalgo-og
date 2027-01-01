"""Whether the AI check helps a strategy: what its page is told."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from desk_world import USER, World, plain, start
from test_routes import client  # noqa: F401 - `client` is a fixture

from database import trade_desk_db as store
from services.risk import Side
from services.trade_desk import ai_results, desk

NOW = datetime(2026, 12, 24, 16, 30)


def started(world: World) -> tuple[int, int]:
    """A running strategy: its run and the strategy it runs."""
    run_id = start(world, plain())
    run = store.get_run(run_id)
    assert run is not None
    return run_id, run["setup_id"]


def said(run_id: int, answer: str, mode: str = "sandbox") -> int:
    store.add_opinion(
        {
            "user_id": USER,
            "run_id": run_id,
            "mode": mode,
            "at": datetime(2026, 12, 24, 10, 5),
            "symbol": "SBIN",
            "exchange": "NSE",
            "action": "BUY",
            "price": 100.0,
            "stop": 99.0,
            "target": 102.0,
            "quantity": 10,
            "answer": answer,
            "reason": "The market is falling.",
            "model": "gemini",
        }
    )
    row = store.db_session.query(store.DeskOpinion).order_by(store.DeskOpinion.id.desc()).first()
    assert row is not None
    return int(row.id)


def closed(run_id: int, symbol: str, ai: str, gross: float, mode: str = "sandbox") -> None:
    row = store.DeskTrade(
        user_id=USER,
        run_id=run_id,
        mode=mode,
        symbol=symbol,
        exchange="NSE",
        action="BUY",
        side="buy",
        product="MIS",
        signal_symbol=symbol,
        signal_exchange="NSE",
        status="closed",
        quantity=10,
        held=0,
        entry_price=100.0,
        gross=gross,
        charges=5.0,
        config={},
        state={"ai": ai},
        created_at=datetime(2026, 12, 24, 10, 5),
        opened_at=datetime(2026, 12, 24, 10, 5),
        closed_at=datetime(2026, 12, 24, 11, 0),
    )
    store.db_session.add(row)
    store.commit()


def test_trades_with_and_without_the_ai_are_apart(world: World) -> None:
    run_id, setup_id = started(world)
    closed(run_id, "SBIN", "Strong trend. (gemini)", 105)
    closed(run_id, "TCS", "", -45)
    closed(run_id, "INFY", "Strong trend. (gemini)", 5, mode="live")
    found = ai_results.results(USER, setup_id, "sandbox", NOW)
    assert found["checked"] == {"trades": 1, "wins": 1, "net": 100.0}
    assert found["unchecked"] == {"trades": 1, "wins": 0, "net": -50.0}
    assert ai_results.results(USER, setup_id + 1, "sandbox", NOW)["checked"]["trades"] == 0


def test_a_refusal_not_worked_out_is_counted_but_not_as_zero(world: World) -> None:
    run_id, setup_id = started(world)
    first, waiting = said(run_id, "skip"), said(run_id, "skip")
    said(run_id, "none")
    said(run_id, "skip", mode="live")
    store.save_refusal_result(first, -250.0)
    found = ai_results.results(USER, setup_id, "sandbox", NOW)
    assert found["refused"] == {"count": 2, "trades": 1, "wins": 0, "net": -250.0}
    assert found["unanswered"] == 1
    by_id: dict[int, Any] = {each["id"]: each for each in found["newest"]}
    assert len(by_id) == 3
    assert by_id[first]["would_have_made"] == -250.0
    assert by_id[waiting]["would_have_made"] is None


def test_the_page_reads_it_for_a_saved_strategy_only(client, world):  # noqa: F811
    from test_routes import saved

    setup_id = saved(world)
    reply = client.get(f"/trade-desk/api/opinions/{setup_id}?mode=sandbox")
    assert reply.json["data"]["refused"]["count"] == 0
    assert client.get(f"/trade-desk/api/opinions/{setup_id}").status_code == 400
    assert client.get("/trade-desk/api/opinions/999?mode=sandbox").status_code == 400


def test_the_page_says_when_prices_were_read(client, world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(desk, "priced_at", {})
    assert client.get("/trade-desk/api/desk?kinds=stock").json["data"]["priced_at"] is None
    run_id = start(world, plain())
    world.signal(run_id, Side.BUY, 100)
    world.step()
    told = client.get("/trade-desk/api/desk?kinds=stock").json["data"]["priced_at"]
    assert told is not None
    assert datetime.fromisoformat(told).replace(tzinfo=None) == world.now.replace(tzinfo=None)
