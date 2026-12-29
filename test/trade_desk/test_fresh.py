"""Starting fresh: what is cleared, what is kept, and what is remembered of the round."""

from __future__ import annotations

from decimal import Decimal

import pytest
from desk_world import USER, World, plain, start, trades
from test_routes import client  # noqa: F401 - the signed-in browser of the desk's routes

from database import sandbox_db, strategy_module_db
from database import trade_desk_db as store
from services import sandbox_reset
from services.risk import Side
from services.trade_desk import desk, fresh, settings
from services.trade_setups.settings import SetupError

MONEY = {"stock_money": 100_000, "option_money": 50_000}


@pytest.fixture(autouse=True)
def account(world: World) -> None:
    """A Sandbox account that has traded."""
    sandbox_db.Base.metadata.create_all(sandbox_db.engine)
    strategy_module_db.Base.metadata.create_all(strategy_module_db.engine)
    session = sandbox_db.db_session
    session.query(sandbox_db.SandboxFunds).filter_by(user_id=USER).delete()
    session.query(sandbox_db.SandboxDailyPnL).filter_by(user_id=USER).delete()
    session.add(
        sandbox_db.SandboxFunds(
            user_id=USER, total_capital=200_000, available_balance=1_234, used_margin=900
        )
    )
    session.commit()


def balance() -> tuple[Decimal, Decimal]:
    sandbox_db.db_session.expire_all()
    fund = sandbox_db.SandboxFunds.query.filter_by(user_id=USER).one()
    return fund.available_balance, fund.used_margin


def buy(world: World, run_id: int) -> None:
    world.signal(run_id, Side.BUY, 100)
    world.step()
    world.step()


def test_the_round_is_saved_and_the_sandbox_starts_again(world: World) -> None:
    run_id = start(world, plain())
    buy(world, run_id)
    world.price(102)
    world.step()
    world.step()
    assert [row["status"] for row in trades()] == ["closed"]
    world.price(100)
    buy(world, run_id)
    world.price(101)
    world.step()

    fresh.start(USER, MONEY, world.now)

    assert trades() == []
    assert store.orders_of([1, 2]) == []
    assert balance() == (Decimal("150000.00"), Decimal("0.00"))
    assert Decimal(sandbox_db.get_config("starting_capital")) == 150_000
    saved = settings.load(USER)
    assert (saved["stock_money"], saved["option_money"]) == (100_000, 50_000)
    (ended,) = store.rounds_of(USER)
    result = ended["result"]
    assert (result["trades"], result["wins"]) == (2, 2)
    # 100 shares: 2 rupees made and closed, 1 rupee made and still open; 1 rupee for each order.
    assert (result["net"], result["charges"]) == (297.0, 3.0)
    assert [(each["name"], each["trades"]) for each in result["strategies"]] == [("Setup 1", 2)]
    assert [each["ended"] for each in result["kept"]] == ["target", "fresh_start"]


def test_a_running_strategy_goes_on_with_its_counts_at_zero(world: World) -> None:
    run_id = start(world, plain())
    buy(world, run_id)
    before = store.get_run(run_id)
    assert before is not None and before["state"]["trades"] == 1
    fresh.start(USER, MONEY, world.now)
    cleared = store.get_run(run_id)
    assert cleared is not None
    assert (cleared["state"], cleared["day"], cleared["limits"]) == ({}, None, None)
    world.step()
    run = store.get_run(run_id)
    assert run is not None
    assert (run["status"], run["state"]["trades"], run["state"]["realized"]) == ("on", 0, 0)
    buy(world, run_id)
    assert [row["status"] for row in trades()] == ["open"]


def test_a_stopped_strategy_does_not_begin_with_the_old_counts(world: World) -> None:
    run_id = start(world, plain())
    buy(world, run_id)
    run = store.get_run(run_id)
    assert run is not None
    store.ask_stop(USER, run_id)
    store.end_run(run_id, world.now.replace(tzinfo=None))
    assert store.earlier_today(USER, run["setup_id"], "sandbox", world.now.date()) is not None
    fresh.start(USER, MONEY, world.now)
    assert store.earlier_today(USER, run["setup_id"], "sandbox", world.now.date()) is None
    assert store.get_run(run_id) is None


def test_live_trades_and_runs_are_untouched(world: World) -> None:
    live, practice = start(world, plain(), mode="live"), start(world, plain())
    buy(world, live)
    buy(world, practice)
    before = store.get_run(live)
    fresh.start(USER, MONEY, world.now)
    assert [(row["run_id"], row["mode"], row["status"]) for row in trades()] == [
        (live, "live", "open")
    ]
    assert store.get_run(live) == before
    assert len(store.orders_of([row["id"] for row in trades()])) == 1


def test_nothing_changes_when_the_account_cannot_be_cleared(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = start(world, plain())
    buy(world, run_id)
    before = trades(), store.get_run(run_id), store.get_settings(USER)

    def fails(*_args: object, **_kwargs: object) -> None:
        raise OSError("The disk is full")

    monkeypatch.setattr(sandbox_reset, "wipe_account", fails)
    with pytest.raises(OSError, match="disk"):
        fresh.start(USER, MONEY, world.now)
    assert (trades(), store.get_run(run_id), store.get_settings(USER)) == before
    assert store.rounds_of(USER) == []
    assert not desk.passing.locked()


def test_a_round_without_trades_is_not_saved(world: World) -> None:
    fresh.start(USER, MONEY, world.now)
    assert store.rounds_of(USER) == []
    assert balance() == (Decimal("150000.00"), Decimal("0.00"))


def test_nothing_is_cleared_while_a_pass_runs(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pass holds its trades in memory, so clearing beside it would bring them back."""
    buy(world, start(world, plain()))
    refused = []

    def in_pass(_ctx: object) -> None:
        try:
            fresh.start(USER, MONEY, world.now)
        except SetupError as error:
            refused.append(str(error))

    monkeypatch.setattr(fresh, "_WAIT", 0.01)
    monkeypatch.setattr(desk, "_pass", in_pass)
    monkeypatch.setattr(desk, "now_ist", lambda: world.now)
    monkeypatch.setattr("services.stock_filter.scan.api_key_for", lambda _user: "key")
    desk.tick()
    assert refused == ["OpenAlgo is placing a trade right now. Try again in a minute."]
    assert [row["status"] for row in trades()] == ["open"]
    fresh.start(USER, MONEY, world.now)
    assert trades() == []


def test_a_desk_that_stays_busy_is_said(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fresh, "_WAIT", 0.01)
    with desk.passing, pytest.raises(SetupError, match="Try again in a minute"):
        fresh.start(USER, MONEY, world.now)
    assert balance()[0] == Decimal("1234.00")


def test_open_runs_of_the_strategy_page_refuse_it(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(strategy_module_db, "count_open_sandbox_runs", lambda _user: 1)
    with pytest.raises(SetupError, match="Strategy page"):
        fresh.start(USER, MONEY, world.now)
    assert balance()[0] == Decimal("1234.00")


@pytest.mark.parametrize("money", [999, True, "100000", None, float("nan")])
def test_wrong_money_is_refused(client, money) -> None:  # noqa: F811 - the fixture
    reply = client.post("/trade-desk/api/fresh", json={"stock_money": money, "option_money": 1000})
    assert (reply.status_code, reply.json["message"]) == (
        400,
        "The money for stocks must be 1,000 rupees or more.",
    )
    assert balance()[0] == Decimal("1234.00")


def test_the_page_shows_what_goes_and_the_rounds(client, world) -> None:  # noqa: F811 - the fixture
    buy(world, start(world, plain()))
    data = client.get("/trade-desk/api/fresh").json["data"]
    assert (data["trades"], data["open"], data["rounds"]) == (1, 1, [])
    assert client.post("/trade-desk/api/fresh", json=MONEY).status_code == 200
    data = client.get("/trade-desk/api/fresh").json["data"]
    assert (data["trades"], data["open"], data["stock_money"]) == (0, 0, 100_000)
    assert [(each["number"], each["trades"]) for each in data["rounds"]] == [(1, 1)]
    assert "kept" not in data["rounds"][0]
