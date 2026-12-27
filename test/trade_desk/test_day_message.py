"""One message after the market closes: what the day made, and why each trade ended."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from desk_world import USER, World, plain, start

from database import trade_desk_db as store
from events.desk_events import SetupDayEvent
from services.alerts.categories import CATEGORY_BY_TOPIC, SETUP_TRADES
from services.alerts.formatting import NOTICE_TYPES, SETUP_DAY, build_message
from services.alerts.router import alert_for
from services.risk import Side
from services.trade_desk import day_message, schedule

INFY = ("INFY", "NSE")


@pytest.fixture
def sent(world: World, monkeypatch: pytest.MonkeyPatch) -> list[SetupDayEvent]:
    """The day's messages that went out. The clock is the made-up market's."""
    out: list[SetupDayEvent] = []

    class Bus:
        """The day's own, because each trade is told on the shared one."""

        def publish(self, event: SetupDayEvent) -> None:
            out.append(event)

    monkeypatch.setattr(day_message, "bus", Bus())
    monkeypatch.setattr(schedule, "now_ist", lambda: world.now)
    monkeypatch.setattr(schedule, "is_trading_day", lambda day: day != date(2026, 12, 25))
    return out


def after_close(world: World, hour: int = 15, minute: int = 35) -> None:
    world.now = world.now.replace(hour=hour, minute=minute, second=40)


def trade(world: World, run_id: int, last: float, instrument: tuple[str, str]) -> None:
    """Buy at 100, then let the price reach its stop loss or target."""
    world.price(100, instrument)
    world.signal(run_id, Side.BUY, 100, instrument=instrument)
    world.step()
    world.step()
    world.price(last, instrument)
    world.step()
    world.step()


def stop(world: World, run_id: int) -> None:
    assert store.ask_stop(USER, run_id)
    store.end_run(run_id, world.now.replace(tzinfo=None))


def test_the_day_is_told_once_with_each_trades_result_and_reason(
    world: World, sent: list[SetupDayEvent]
) -> None:
    run_id = start(world, plain())
    trade(world, run_id, 102, ("SBIN", "NSE"))
    trade(world, run_id, 99, INFY)
    after_close(world)
    schedule.day_message_tick()
    schedule.day_message_tick()
    (event,) = sent
    assert event.username == USER
    assert event.lines == (
        "Sandbox: 2 trades closed, 1 won, made 96 rupees after charges of 4 rupees.",
        "SBIN made 198 rupees because the target was reached (Setup 1).",
        "INFY lost 102 rupees because the stop loss was hit (Setup 1).",
    )


def test_live_and_sandbox_are_told_apart(world: World, sent: list[SetupDayEvent]) -> None:
    sandbox, live = start(world, plain()), start(world, plain(), mode="live")
    trade(world, sandbox, 102, ("SBIN", "NSE"))
    trade(world, live, 99, INFY)
    after_close(world)
    schedule.day_message_tick()
    assert [line for line in sent[0].lines if "closed" in line] == [
        "Live: 1 trade closed, 0 won, lost 102 rupees after charges of 2 rupees.",
        "Sandbox: 1 trade closed, 1 won, made 198 rupees after charges of 2 rupees.",
    ]


def test_what_is_still_open_and_what_did_not_trade_is_said(
    world: World, sent: list[SetupDayEvent]
) -> None:
    swing, quiet = start(world, plain("swing"), "swing"), start(world, plain())
    world.signal(swing, Side.BUY, 100)
    world.step()
    world.step()
    store.change_run(quiet, note="Looked at 40 stocks at 14:30.")
    after_close(world)
    schedule.day_message_tick()
    assert sent[0].lines == (
        "Sandbox, still open: SBIN.",
        f"{store.runs_of(USER)[quiet][2]} (Sandbox) took no trade today. "
        "Looked at 40 stocks at 14:30.",
    )


def test_a_long_day_names_the_first_trades_and_counts_the_rest(
    world: World, sent: list[SetupDayEvent], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(day_message, "MOST_TRADES", 1)
    run_id = start(world, plain())
    trade(world, run_id, 102, ("SBIN", "NSE"))
    trade(world, run_id, 99, INFY)
    after_close(world)
    schedule.day_message_tick()
    assert [line.split()[0] for line in sent[0].lines] == ["Sandbox:", "SBIN", "And"]
    assert sent[0].lines[-1] == "And 1 more on the Run page."


def test_nothing_is_sent_before_the_close_or_on_a_holiday(
    world: World, sent: list[SetupDayEvent]
) -> None:
    start(world, plain())
    after_close(world, 15, 34)
    schedule.day_message_tick()
    after_close(world)
    world.now += timedelta(days=1)
    schedule.day_message_tick()
    assert sent == []
    world.now -= timedelta(days=1)
    # A computer that was off sends it when it is on again.
    after_close(world, 21, 5)
    schedule.day_message_tick()
    assert len(sent) == 1


def test_nothing_is_sent_when_it_is_off(world: World, sent: list[SetupDayEvent]) -> None:
    start(world, plain())
    store.save_settings(USER, {**store.get_settings(USER), "day_message": False})
    after_close(world)
    schedule.day_message_tick()
    assert sent == []


def test_a_trader_with_nothing_running_gets_nothing(
    world: World, sent: list[SetupDayEvent]
) -> None:
    run_id = start(world, plain())
    stop(world, run_id)
    after_close(world)
    schedule.day_message_tick()
    assert sent == []


def test_a_strategy_stopped_after_it_traded_is_still_told(
    world: World, sent: list[SetupDayEvent]
) -> None:
    run_id = start(world, plain())
    trade(world, run_id, 102, ("SBIN", "NSE"))
    stop(world, run_id)
    after_close(world)
    schedule.day_message_tick()
    assert sent[0].lines[0].startswith("Sandbox: 1 trade closed")


def test_two_passes_at_once_send_one_message(
    world: World, sent: list[SetupDayEvent], monkeypatch: pytest.MonkeyPatch
) -> None:
    start(world, plain())
    after_close(world)
    claim = store.claim_day

    def second_pass_first(user_id: str, day: date) -> bool:
        # The other pass gets there between this one's reading and its claim.
        monkeypatch.setattr(store, "claim_day", claim)
        assert day_message.send(USER, world.now)
        return claim(user_id, day)

    monkeypatch.setattr(store, "claim_day", second_pass_first)
    assert day_message.send(USER, world.now) is False
    assert len(sent) == 1


def test_the_message_goes_to_the_strategies_alert_group() -> None:
    event = SetupDayEvent(username=USER, lines=("Sandbox: 1 trade closed.", "SBIN made 5."))
    alert = alert_for(event)
    assert alert is not None
    assert CATEGORY_BY_TOPIC[event.topic] == alert.category == SETUP_TRADES
    assert (alert.api_type, alert.username) == (SETUP_DAY, USER)
    assert SETUP_DAY in NOTICE_TYPES
    message = build_message(alert.api_type, alert.request_data, {}, datetime(2026, 12, 24, 15, 35))
    assert (message.title, message.banner) == ("Your strategies today", None)
    assert message.lines == ("Sandbox: 1 trade closed.", "SBIN made 5.")
