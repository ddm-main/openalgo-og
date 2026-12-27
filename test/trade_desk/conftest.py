"""The made-up broker every test of the running strategies starts from."""

from __future__ import annotations

import pytest
from desk_world import World

from database import trade_desk_db as store
from database import trade_setups_db
from events.agent_events import NeedsYouEvent
from events.desk_events import SetupTradeEvent
from services.strategy_module import order_dispatch
from services.trade_desk import crossings, desk, live_candles, market, signals


def no_feed(_api_key: str) -> live_candles.Client:
    raise ConnectionError("No feed in this test.")


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    for module in (store, trade_setups_db):
        module.Base.metadata.create_all(module.engine)
        for table in reversed(module.Base.metadata.sorted_tables):
            module.db_session.execute(table.delete())
        module.db_session.commit()
    signals.found.clear()
    signals._read.clear()
    # Tests have no price feed; the ones about live candles give their own.
    monkeypatch.setattr(
        live_candles, "newest", live_candles.Newest(live_candles.LiveCandles(no_feed))
    )
    desk._flips.clear()
    desk._waiting.clear()
    crossings._standing.clear()
    made = World()
    made.price(100)
    monkeypatch.setattr(order_dispatch, "dispatch_order", made.place)
    monkeypatch.setattr(order_dispatch, "fetch_order_status", made.status)
    monkeypatch.setattr(order_dispatch, "cancel_order", made.cancel)
    monkeypatch.setattr(
        market,
        "prices",
        lambda wanted, _key: {key: made.prices[key] for key in wanted if key in made.prices},
    )
    monkeypatch.setattr(market, "net_held", made.net)
    monkeypatch.setattr(market, "contract", lambda _instrument: (0.05, 1))
    monkeypatch.setattr(market, "charge", lambda *_args: 1.0)

    def publish(event: SetupTradeEvent | NeedsYouEvent) -> None:
        said = made.told if isinstance(event, SetupTradeEvent) else made.alerts
        said.append(event.text)

    monkeypatch.setattr("services.trade_desk.context.bus.publish", publish)
    return made
