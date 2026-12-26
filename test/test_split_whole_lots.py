"""A split order sends whole lots, or nothing."""

from types import SimpleNamespace

import pytest

import restx_api  # noqa: F401  # loads the order services in the order the app does
import services.options_multiorder_service as multi
import services.split_lots as split_lots
import services.split_order_service as split

SYMBOL = "NIFTY30DEC2624000CE"


@pytest.fixture(autouse=True)
def _nifty_lot(monkeypatch):
    monkeypatch.setattr(split_lots, "get_symbol_info", lambda *_a: SimpleNamespace(lotsize=75))


@pytest.mark.parametrize("quantity,split_size", [(150, 75), (300, 150), (75, 100), (75, 75)])
def test_a_split_into_whole_lots_is_allowed(quantity, split_size):
    assert split_lots.whole_lot_refusal(SYMBOL, "NFO", quantity, split_size) is None


def test_a_split_of_part_of_a_lot_is_refused_with_a_size_that_works():
    refusal = split_lots.whole_lot_refusal(SYMBOL, "NFO", 300, 160)
    assert refusal is not None
    assert "such as 150" in refusal


def test_a_quantity_of_part_of_a_lot_is_refused():
    refusal = split_lots.whole_lot_refusal(SYMBOL, "NFO", 100, 75)
    assert refusal is not None
    assert "100 is not a whole number of lots" in refusal


@pytest.mark.parametrize("info", [None, SimpleNamespace(lotsize=None), SimpleNamespace(lotsize=0)])
def test_an_unknown_lot_size_is_refused(monkeypatch, info):
    monkeypatch.setattr(split_lots, "get_symbol_info", lambda *_a: info)
    refusal = split_lots.whole_lot_refusal(SYMBOL, "NFO", 150, 75)
    assert refusal is not None
    assert "master contract" in refusal


def test_shares_split_by_any_size():
    assert split_lots.whole_lot_refusal("SBIN", "NSE", 150, 100) is None


def test_the_split_order_sends_nothing_when_refused(monkeypatch):
    sent = []
    monkeypatch.setattr(split, "get_analyze_mode", lambda: False)
    monkeypatch.setattr(split, "bus", SimpleNamespace(publish=lambda *_a, **_k: None))
    monkeypatch.setattr(split, "import_broker_module", lambda name: sent.append(name))
    data = {"symbol": SYMBOL, "exchange": "NFO", "quantity": 150, "splitsize": 100}

    ok, response, status = split.split_order_with_auth(dict(data), "token", "fake", dict(data))

    assert (ok, status, sent) == (False, 400, [])
    assert "lots of 75" in response["message"]


def test_a_refused_leg_stops_the_legs_before_it(monkeypatch):
    """The buy leg is fine; sending it alone would leave half a strategy."""
    sent = []
    monkeypatch.setattr(multi, "get_analyze_mode", lambda: False)
    monkeypatch.setattr(multi, "get_underlying_ltp", lambda *_a: (True, 24000.0, ""))
    monkeypatch.setattr(
        multi,
        "resolve_leg_symbol",
        lambda *_a, **_k: (True, {"symbol": SYMBOL, "exchange": "NFO"}, 200),
    )
    monkeypatch.setattr(multi, "place_order", lambda **order: sent.append(order))
    leg = {"offset": "ATM", "option_type": "CE", "quantity": 150}
    data = {
        "underlying": "NIFTY",
        "exchange": "NSE_INDEX",
        "legs": [{**leg, "action": "BUY"}, {**leg, "action": "SELL", "splitsize": 100}],
    }

    ok, response, status = multi.process_multiorder_with_auth(data, "token", "fake", "key", data)

    assert (ok, status, sent) == (False, 400, [])
    assert response["message"].startswith("Leg 2:")
