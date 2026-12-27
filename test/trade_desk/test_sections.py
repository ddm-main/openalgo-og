"""What stocks and options may use together, which signal goes first, and what a trade says."""

from __future__ import annotations

from collections import Counter

import pytest
from desk_world import SBIN, USER, World, plain, start, trades, words

from database import trade_desk_db as store
from services.alerts.categories import CATEGORY_BY_TOPIC, SETUP_TRADES
from services.alerts.formatting import SETUP_TRADE, build_message
from services.alerts.router import alert_for
from services.risk import Side
from services.trade_desk import market, settings
from services.trade_desk.context import Context
from services.trade_setups.settings import SetupError

INFY = ("INFY", "NSE")


def limit(**changes: object) -> None:
    store.save_settings(USER, {**store.get_settings(USER), **changes})


def test_a_section_opens_no_more_trades_than_allowed_across_its_setups(world: World) -> None:
    first, second = start(world, plain()), start(world, plain())
    limit(stock_open=1)
    world.price(100, INFY)
    world.signal(first, Side.BUY, 100)
    world.signal(second, Side.BUY, 100, instrument=INFY)
    world.step()
    assert [row["symbol"] for row in trades()] == ["SBIN"]
    assert "Buy signal in INFY not traded: the most open stock trades allowed is 1." in words()


def test_a_place_opens_again_when_a_trade_closes(world: World) -> None:
    run_id = start(world, plain())
    limit(stock_open=1)
    world.price(100, INFY)
    world.signal(run_id, Side.BUY, 100)
    world.step()
    world.step()
    world.price(102)
    world.step()
    world.step()
    world.signal(run_id, Side.BUY, 100, instrument=INFY)
    world.step()
    world.step()
    assert [(row["symbol"], row["status"]) for row in trades()] == [
        ("SBIN", "closed"),
        ("INFY", "open"),
    ]


def test_only_the_same_section_and_mode_share_places(world: World) -> None:
    stock, swing = start(world, plain()), start(world, plain("swing"), "swing")
    option, live = start(world, plain("option"), "option"), start(world, plain(), mode="live")
    world.signal(stock, Side.BUY, 100)
    world.step()
    ctx = Context(USER, "key", world.now)
    assert [len(ctx.of_section(run_id)) for run_id in (stock, swing, option, live)] == [1, 1, 0, 0]


def test_a_section_spends_no_more_than_its_money_across_its_setups(world: World) -> None:
    first, second = start(world, plain()), start(world, plain())
    limit(stock_money=15_000)
    world.price(100, INFY)
    world.signal(first, Side.BUY, 100)
    world.signal(second, Side.BUY, 100, instrument=INFY)
    world.step()
    # The first takes 100 shares for 10,000, which leaves 5,000 for the second.
    assert [(row["symbol"], row["quantity"]) for row in trades()] == [("SBIN", 100), ("INFY", 50)]


def test_a_section_with_no_money_left_says_so(world: World) -> None:
    first, second = start(world, plain()), start(world, plain())
    limit(stock_money=10_000)
    world.price(100, INFY)
    world.signal(first, Side.BUY, 100)
    world.signal(second, Side.BUY, 100, instrument=INFY)
    world.step()
    assert len(trades()) == 1
    assert "Buy signal in INFY not traded: the money for stock trades is in use." in words()


def test_the_strongest_signal_takes_the_last_place(world: World) -> None:
    run_id = start(world, plain())
    limit(stock_open=1)
    world.price(100, INFY)
    world.signal(run_id, Side.BUY, 100, strength=1.2)
    world.signal(run_id, Side.BUY, 100, instrument=INFY, strength=3.0)
    world.step()
    assert [row["symbol"] for row in trades()] == ["INFY"]


def test_a_trade_says_its_reason_and_amounts_when_it_opens_and_closes(world: World) -> None:
    run_id = start(world, plain())
    world.signal(run_id, Side.BUY, 100, why="Supertrend turned up, with volume 2.1 times usual")
    world.step()
    world.step()
    world.price(102)
    world.step()
    world.step()
    assert world.told == [
        "Bought 100 SBIN at 100.00 (10,000 rupees) because Supertrend turned up, with volume "
        "2.1 times usual. Stop loss 99.00, target 102.00, 100 rupees at risk.",
        "Closed 100 SBIN at 102.00 because the target was reached. It made 198.00 rupees after "
        "charges.",
    ]
    assert trades()[0]["state"]["why"] == "Supertrend turned up, with volume 2.1 times usual"
    assert world.alerts == []


def test_a_losing_trade_says_it_lost(world: World) -> None:
    run_id = start(world, plain())
    world.signal(run_id, Side.BUY, 100)
    world.step()
    world.step()
    world.price(99)
    world.step()
    world.step()
    assert world.told[-1].endswith("It lost 102.00 rupees after charges.")


def test_a_trade_reaches_the_alert_channels_as_its_own_group() -> None:
    from events.desk_events import SetupTradeEvent

    event = SetupTradeEvent(
        username=USER, setup="Opening range", mode="sandbox", opened=True, text="Bought 1 SBIN."
    )
    alert = alert_for(event)
    assert alert is not None
    assert CATEGORY_BY_TOPIC[event.topic] == alert.category == SETUP_TRADES
    assert (alert.api_type, alert.username) == (SETUP_TRADE, USER)
    message = build_message(alert.api_type, alert.request_data, {})
    assert message.title == "Sandbox: trade opened"
    assert message.banner is None
    assert message.lines[:2] == ("Strategy: Opening range", "Bought 1 SBIN.")


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"stock_money": 999}, "money for stocks"),
        ({"option_money": "100000"}, "money for options"),
        ({"option_money": True}, "money for options"),
        ({"stock_open": 0}, "open trades for stocks"),
        ({"stock_open": 51}, "open trades for stocks"),
        ({"option_open": 2.0}, "open trades for options"),
    ],
)
def test_a_wrong_section_value_is_refused(change: dict[str, object], said: str) -> None:
    with pytest.raises(SetupError, match=said):
        settings.parse({**settings.START, **change})


def test_settings_saved_before_sections_get_their_starting_values(world: World) -> None:
    store.save_settings(USER, {"total_on": True, "total_loss": 900})
    config = settings.load(USER)
    assert settings.section(config, "swing") == settings.Section("stock", 100_000, 5)
    assert settings.section(config, "option") == settings.Section("option", 100_000, 5)


@pytest.mark.parametrize(
    ("chosen", "held", "readable", "reason"),
    [
        (False, 10, True, None),
        (True, 0, True, None),
        (True, 10, True, "you already hold it."),
        (True, 0, False, "your broker did not say which stocks you already hold."),
    ],
)
def test_a_stock_already_held_is_left_out_when_chosen(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    chosen: bool,
    held: int,
    readable: bool,
    reason: str | None,
) -> None:
    run_id = start(world, plain())
    limit(skip_held=chosen)
    asked: list[tuple[str, str]] = []

    def net_held(mode: str, product: str, *_: object) -> Counter[tuple[str, str]] | None:
        asked.append((mode, product))
        if product != "CNC":
            return world.net()
        return Counter({SBIN: held}) if readable else None

    monkeypatch.setattr(market, "net_held", net_held)
    world.signal(run_id, Side.BUY, 100)
    world.step()
    assert bool(trades()) is (reason is None)
    assert (("sandbox", "CNC") in asked) is chosen
    if reason is not None:
        assert f"Buy signal in SBIN not traded: {reason}" in words()
