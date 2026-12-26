"""Unit tests for the real-time order-update adapters.

Covers the pure normalization layer of every broker order-update adapter —
sample payloads are taken from each broker's API documentation
(broker-api-docs/) — plus the Nubra protobuf wire decoder, the
to_openalgo_symbol helper, and the postback normalizers. No sockets are
opened: normalize() and the maps are exercised directly.
"""

import atexit
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Env must be set before importing database-backed modules (engine + PEPPER
# bind at import time). Mirrors test_auth_upsert_multisession.py.
TEST_DB = Path(__file__).resolve().parents[1] / "tmp" / "test_order_update_adapters.db"
TEST_DB.parent.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("DATABASE_URL", f"sqlite:///{TEST_DB.as_posix()}")
os.environ.setdefault("API_KEY_PEPPER", "a" * 64)
atexit.register(lambda: TEST_DB.unlink(missing_ok=True))

# websocket_proxy must load before broker.*.streaming modules (the packages
# import each other; the cycle only resolves in this order — same as app.py).
import websocket_proxy  # noqa: E402, F401
from websocket_proxy.order_adapter import _RECONNECT_BACKOFFS, to_openalgo_symbol  # noqa: E402

# ---------------------------------------------------------------------------
# to_openalgo_symbol helper
# ---------------------------------------------------------------------------


def test_to_openalgo_symbol_falls_back_to_broker_symbol():
    # No master-contract row for this fake symbol -> raw value passes through.
    assert to_openalgo_symbol("FAKE-XYZ-EQ", "NSE") == "FAKE-XYZ-EQ"
    assert to_openalgo_symbol("", "") == ""


def test_to_openalgo_symbol_prefers_token_lookup(monkeypatch):
    import database.token_db as token_db

    monkeypatch.setattr(token_db, "get_symbol", lambda token, exchange: "NHPC")
    monkeypatch.setattr(token_db, "get_oa_symbol", lambda symbol, exchange: "WRONG")
    assert to_openalgo_symbol("NHPC-EQ", "NSE", token="NSE_EQ|INE848E01016") == "NHPC"


def test_to_openalgo_symbol_uses_brsymbol_lookup(monkeypatch):
    import database.token_db as token_db

    monkeypatch.setattr(token_db, "get_symbol", lambda token, exchange: None)
    monkeypatch.setattr(token_db, "get_oa_symbol", lambda symbol, exchange: "SBIN")
    assert to_openalgo_symbol("SBIN-EQ", "NSE") == "SBIN"


def test_reconnect_backoff_is_bounded():
    assert _RECONNECT_BACKOFFS[0] >= 1
    assert max(_RECONNECT_BACKOFFS) <= 60


# ---------------------------------------------------------------------------
# Zerodha — Kite ticker text frames (12-postbacks.md payload shape)
# ---------------------------------------------------------------------------


def _zerodha_adapter():
    from broker.zerodha.streaming.zerodha_order_adapter import ZerodhaOrderUpdateAdapter

    return ZerodhaOrderUpdateAdapter(user_id="u", api_key="k", access_token="t")


def test_zerodha_normalize_complete():
    fields = _zerodha_adapter().normalize(json.dumps({
        "type": "order",
        "data": {
            "order_id": "220303000308932", "status": "COMPLETE",
            "tradingsymbol": "SBIN", "exchange": "NSE",
            "transaction_type": "BUY", "order_type": "MARKET", "product": "CNC",
            "quantity": 1, "filled_quantity": 1, "pending_quantity": 0,
            "average_price": 470, "price": 0, "trigger_price": 0,
        },
    }))
    assert fields["order_status"] == "complete"
    assert fields["action"] == "BUY"
    assert fields["pricetype"] == "MARKET"
    assert fields["average_price"] == 470.0


def test_zerodha_ignores_binary_and_non_order_frames():
    adapter = _zerodha_adapter()
    assert adapter.normalize(b"\x00\x01\x02") is None  # binary tick/heartbeat
    assert adapter.normalize(json.dumps({"type": "message", "data": "hello"})) is None


def test_zerodha_rejected_carries_status_message():
    fields = _zerodha_adapter().normalize(json.dumps({
        "type": "order",
        "data": {"order_id": "1", "status": "REJECTED", "tradingsymbol": "SBIN",
                 "exchange": "NSE", "status_message": "RMS: margin shortfall"},
    }))
    assert fields["order_status"] == "rejected"
    assert fields["rejection_reason"] == "RMS: margin shortfall"


def test_trigger_pending_is_a_first_class_status():
    """SL orders waiting on their trigger report the canonical OpenAlgo
    'trigger pending' status (matching the REST orderbook vocabulary),
    not a collapsed 'open'."""
    fields = _zerodha_adapter().normalize(json.dumps({
        "type": "order",
        "data": {"order_id": "1", "status": "TRIGGER PENDING", "tradingsymbol": "SBIN",
                 "exchange": "NSE", "order_type": "SL", "trigger_price": 800},
    }))
    assert fields["order_status"] == "trigger pending"



# ---------------------------------------------------------------------------
# Dhan — Live Order Update WS (13-live-order-update.md sample)
# ---------------------------------------------------------------------------


def _dhan_adapter():
    from broker.dhan.streaming.dhan_order_adapter import DhanOrderUpdateAdapter

    return DhanOrderUpdateAdapter(user_id="u", client_id="c", access_token="t")


def test_dhan_normalize_doc_sample():
    fields = _dhan_adapter().normalize(json.dumps({
        "Type": "order_alert",
        "Data": {
            "Exchange": "NSE", "Segment": "E", "OrderNo": "1124091136546",
            "Symbol": "IDEA", "TxnType": "B", "OrderType": "LMT", "Product": "C",
            "Status": "Cancelled", "Quantity": 1, "TradedQty": 0,
            "Price": 13, "TriggerPrice": 0, "AvgTradedPrice": 0,
        },
    }))
    assert fields["order_status"] == "cancelled"
    assert fields["pricetype"] == "LIMIT"
    assert fields["product"] == "CNC"
    assert fields["action"] == "BUY"
    assert fields["exchange"] == "NSE"


def test_dhan_derivative_segment_maps_to_nfo():
    fields = _dhan_adapter().normalize(json.dumps({
        "Type": "order_alert",
        "Data": {"Exchange": "NSE", "Segment": "D", "OrderNo": "1",
                 "Symbol": "NIFTY-Jul2026-FUT", "TxnType": "S", "OrderType": "MKT",
                 "Product": "M", "Status": "TRADED", "Quantity": 65, "TradedQty": 65},
    }))
    assert fields["exchange"] == "NFO"
    assert fields["order_status"] == "complete"
    assert fields["product"] == "NRML"


def test_dhan_ignores_non_order_frames():
    assert _dhan_adapter().normalize(json.dumps({"Type": "login_ack"})) is None


# ---------------------------------------------------------------------------
# Fyers — order WS / postback numeric codes (FYERS_API_v3.md)
# ---------------------------------------------------------------------------


def _fyers_adapter():
    from broker.fyers.streaming.fyers_order_adapter import FyersOrderUpdateAdapter

    return FyersOrderUpdateAdapter(user_id="u", app_id="a", access_token="t")


def test_fyers_normalize_filled_fno():
    fields = _fyers_adapter().normalize(json.dumps({
        "id": "23071800238607", "status": 2, "symbol": "NSE:ABCAPITAL23JUL190CE",
        "qty": 5400, "filledQty": 5400, "remainingQuantity": 0, "side": -1,
        "type": 2, "productType": "MARGIN", "tradedPrice": 2.15,
        "limitPrice": 2.15, "stopPrice": 0, "exchange": 10, "segment": 11,
        "message": "Completed",
    }))
    assert fields["order_status"] == "complete"
    assert fields["action"] == "SELL"
    assert fields["pricetype"] == "MARKET"
    assert fields["exchange"] == "NFO"  # NSE (10) + F&O segment (11)


def test_fyers_rejected_carries_message():
    fields = _fyers_adapter().normalize(json.dumps({
        "id": "1", "status": 5, "symbol": "NSE:SBIN-EQ", "qty": 1, "filledQty": 0,
        "side": 1, "type": 1, "exchange": 10, "segment": 10,
        "message": "insufficient funds",
    }))
    assert fields["order_status"] == "rejected"
    assert fields["rejection_reason"] == "insufficient funds"
    assert fields["exchange"] == "NSE"


# ---------------------------------------------------------------------------
# Upstox — portfolio stream (21c/23 payload shape; live-verified fields)
# ---------------------------------------------------------------------------


def _upstox_adapter():
    from broker.upstox.streaming.upstox_order_adapter import UpstoxOrderUpdateAdapter

    return UpstoxOrderUpdateAdapter(user_id="u", access_token="t")


def test_upstox_normalize_rejected_with_rms_reason():
    fields = _upstox_adapter().normalize(json.dumps({
        "update_type": "order", "order_id": "260715000344871",
        "trading_symbol": "NHPC-EQ", "exchange": "NSE", "transaction_type": "BUY",
        "quantity": 1, "price": 50, "trigger_price": 0, "order_type": "LIMIT",
        "product": "D", "status": "rejected",
        "status_message": "RMS:Rule: Check circuit limit ... Circuit breach",
        "filled_quantity": 0, "pending_quantity": 0, "average_price": 0,
    }))
    assert fields["order_status"] == "rejected"
    assert fields["rejection_reason"].startswith("RMS:Rule")
    assert fields["product"] == "CNC"  # D -> CNC


def test_upstox_ignores_position_updates():
    assert _upstox_adapter().normalize(json.dumps({"update_type": "position"})) is None


# ---------------------------------------------------------------------------
# AliceBlue / Definedge — Noren om frames (10-webhooks.md / 11-order-update.md)
# ---------------------------------------------------------------------------


class _FakeWs:
    """Minimal websocket stand-in: records frames and close() calls."""

    def __init__(self):
        self.sent = []
        self.closed = False

    def send(self, payload):
        self.sent.append(json.loads(payload))

    def close(self):
        self.closed = True


def _noren_adapters():
    from broker.shoonya.streaming.shoonya_order_adapter import ShoonyaOrderUpdateAdapter

    return [
        ("shoonya", ShoonyaOrderUpdateAdapter(user_id="u", shoonya_uid="FA123", susertoken="s"), "FA123"),
    ]


def test_noren_connect_frame_carries_accesstoken_not_usertoken():
    # The published Shoonya doc says "usertoken"; the live client (and every
    # adapter here) sends "accesstoken" with source=API. Pin that.
    for name, adapter, uid in _noren_adapters():
        ws = _FakeWs()
        adapter.on_open_extra(ws)
        assert len(ws.sent) == 1, name
        frame = ws.sent[0]
        assert frame["t"] == "a", name
        assert frame["uid"] == uid and frame["actid"] == uid, name
        assert frame["source"] == "API", name
        assert frame["accesstoken"] == "s", name
        # The composite "<uid>:::<bearer>" auth token must never reach the wire.
        assert ":::" not in json.dumps(frame), name


def test_noren_ack_subscribes_except_tradesmart():
    for name, adapter, uid in _noren_adapters():
        ws = _FakeWs()
        adapter._ws = ws
        assert adapter.normalize(json.dumps({"t": "ak", "s": "OK"})) is None, name
        if name == "tradesmart":
            # Doc task table: order updates are "automatic", no request frame.
            assert ws.sent == [], name
        else:
            assert ws.sent == [{"t": "o", "actid": uid}], name
        assert not ws.closed, name


def test_noren_failed_ack_closes_socket_for_reconnect():
    # A refused auth that the broker holds open would otherwise leave the
    # adapter "connected" but subscribed to nothing, silent forever.
    for name, adapter, _uid in _noren_adapters():
        ws = _FakeWs()
        adapter._ws = ws
        assert adapter.normalize(json.dumps({"t": "ak", "s": "NOT_OK"})) is None, name
        assert ws.closed, name
        assert ws.sent == [], name


def test_noren_ack_without_socket_is_survivable():
    # _ws already cleared by a race with reconnect: no crash, no event.
    for name, adapter, _uid in _noren_adapters():
        adapter._ws = None
        assert adapter.normalize(json.dumps({"t": "ak", "s": "Ok"})) is None, name


def test_noren_ignores_non_order_frames():
    # hk (heartbeat ack), ok/uok (subscribe acks), tf/df (market data) and the
    # TradeSmart-only am/rm/ms feeds must all produce no order event.
    for name, adapter, _uid in _noren_adapters():
        for frame in ("hk", "ok", "uok", "tk", "tf", "dk", "df", "am", "rm", "ms"):
            assert adapter.normalize(json.dumps({"t": frame})) is None, (name, frame)
        assert adapter.normalize("not json at all") is None, name


def test_noren_trigger_pending_stays_distinct_on_the_push_path():
    # Underscore spelling from the wire; the push path keeps "trigger pending"
    # distinct (the REST orderbook deliberately folds it into "open" instead).
    for name, adapter, _uid in _noren_adapters():
        fields = adapter.normalize(json.dumps({
            "t": "om", "norenordno": "25073100000123", "tsym": "NHPC-EQ", "exch": "NSE",
            "qty": "100", "fillshares": "0", "prc": "85.5", "trgprc": "86",
            "prctyp": "SL-LMT", "trantype": "S", "prd": "M", "status": "TRIGGER_PENDING",
        }))
        assert fields["order_status"] == "trigger pending", name
        assert fields["pricetype"] == "SL", name
        assert fields["product"] == "NRML", name
        assert fields["action"] == "SELL", name
        assert fields["trigger_price"] == 86.0, name
        assert fields["pending_quantity"] == 100, name


def test_noren_terminal_statuses_and_partial_fill():
    for name, adapter, _uid in _noren_adapters():
        complete = adapter.normalize(json.dumps({
            "t": "om", "norenordno": "1", "tsym": "INFY-EQ", "exch": "NSE",
            "qty": "10", "fillshares": "10", "avgprc": "1500.5", "prctyp": "LMT",
            "trantype": "B", "prd": "C", "status": "COMPLETE",
        }))
        assert complete["order_status"] == "complete", name
        assert complete["product"] == "CNC", name
        assert complete["filled_quantity"] == 10 and complete["pending_quantity"] == 0, name
        assert complete["average_price"] == 1500.5, name

        # Noren spells it CANCELED (one L); OpenAlgo's vocabulary is cancelled.
        cancelled = adapter.normalize(json.dumps({
            "t": "om", "norenordno": "2", "tsym": "INFY-EQ", "exch": "NSE",
            "qty": "10", "fillshares": "0", "prctyp": "LMT", "trantype": "B",
            "prd": "I", "status": "CANCELED",
        }))
        assert cancelled["order_status"] == "cancelled", name
        assert cancelled["product"] == "MIS", name

        rejected = adapter.normalize(json.dumps({
            "t": "om", "norenordno": "3", "tsym": "INFY-EQ", "exch": "NSE",
            "qty": "10", "fillshares": "0", "prctyp": "MKT", "trantype": "S",
            "prd": "I", "status": "REJECTED", "rejreason": "RED:Margin Shortfall",
        }))
        assert rejected["order_status"] == "rejected", name
        assert rejected["rejection_reason"] == "RED:Margin Shortfall", name
        assert rejected["pricetype"] == "MARKET", name

        # Partial fill is still an open order, not a complete one.
        partial = adapter.normalize(json.dumps({
            "t": "om", "norenordno": "4", "tsym": "INFY-EQ", "exch": "NSE",
            "qty": "100", "fillshares": "40", "prctyp": "LMT", "trantype": "B",
            "prd": "M", "status": "OPEN", "reporttype": "Fill",
        }))
        assert partial["order_status"] == "open", name
        assert partial["filled_quantity"] == 40 and partial["pending_quantity"] == 60, name


def test_noren_reporttype_fallback_when_status_is_unmapped():
    # Terminal state carried only in reporttype. "Fill" is deliberately NOT a
    # completion signal — it rides along with partial fills too.
    for name, adapter, _uid in _noren_adapters():
        fields = adapter.normalize(json.dumps({
            "t": "om", "norenordno": "5", "tsym": "INFY-EQ", "exch": "NSE",
            "qty": "1", "fillshares": "0", "prctyp": "LMT", "trantype": "B",
            "prd": "I", "status": "SOMETHING_NEW", "reporttype": "Canceled",
        }))
        assert fields["order_status"] == "cancelled", name


def test_shoonya_reads_the_norenoordno_typo():
    # Shoonya's order-feed table spells the order number with a double o;
    # every other Noren payload uses norenordno. Both adapters read either.
    for name, adapter, _uid in _noren_adapters():
        fields = adapter.normalize(json.dumps({
            "t": "om", "norenoordno": "25073100000999", "tsym": "INFY-EQ",
            "exch": "NSE", "qty": "1", "fillshares": "1", "prctyp": "LMT",
            "trantype": "B", "prd": "I", "status": "COMPLETE",
        }))
        assert fields["orderid"] == "25073100000999", name


# ---------------------------------------------------------------------------
# Angel — smart-order-update frames (11-websocket-order-status.md)
# ---------------------------------------------------------------------------


def _angel_adapter():
    from broker.angel.streaming.angel_order_adapter import AngelOrderUpdateAdapter

    return AngelOrderUpdateAdapter(user_id="u", auth_token="t")


def test_angel_status_codes_and_maps():
    fields = _angel_adapter().normalize(json.dumps({
        "order-status": "AB05",
        "orderData": {
            "orderid": "1111111", "tradingsymbol": "SBIN-EQ", "exchange": "NSE",
            "transactiontype": "BUY", "quantity": "1", "filledshares": "1",
            "unfilledshares": "0", "ordertype": "STOPLOSS_LIMIT",
            "producttype": "DELIVERY", "price": 551, "triggerprice": 550,
            "averageprice": 551,
        },
    }))
    assert fields["order_status"] == "complete"  # AB05
    assert fields["pricetype"] == "SL"
    assert fields["product"] == "CNC"


def test_angel_connection_ack_ignored():
    assert _angel_adapter().normalize(json.dumps({
        "order-status": "AB00", "orderData": {"orderid": ""},
    })) is None


def test_postback_normalizers_map_to_common_format():
    import blueprints.postback as pb

    samples = {
        "zerodha": {"order_id": "1", "status": "COMPLETE", "tradingsymbol": "SBIN",
                    "exchange": "NSE", "transaction_type": "BUY", "quantity": 1,
                    "filled_quantity": 1, "average_price": 470},
        "dhan": {"orderId": "2", "orderStatus": "TRADED", "tradingSymbol": "SBIN",
                 "exchangeSegment": "NSE_EQ", "transactionType": "BUY", "quantity": 1,
                 "filled_qty": 1, "orderType": "MARKET", "productType": "CNC"},
        "fyers": {"id": "3", "status": 2, "symbol": "NSE:SBIN-EQ", "qty": 1,
                  "filledQty": 1, "side": 1, "type": 2, "productType": "CNC",
                  "exchange": 10, "segment": 10},
        "upstox": {"update_type": "order", "order_id": "4", "status": "complete",
                   "trading_symbol": "SBIN-EQ", "exchange": "NSE",
                   "transaction_type": "BUY", "quantity": 1, "filled_quantity": 1,
                   "order_type": "MARKET", "product": "D"},
        "angel": {"orderid": "5", "orderstatus": "complete",
                  "tradingsymbol": "SBIN-EQ", "exchange": "NSE",
                  "transactiontype": "BUY", "quantity": "1", "filledshares": "1",
                  "unfilledshares": "0", "ordertype": "MARKET",
                      "prctyp": "MKT", "pcode": "CNC"},
    }
    for broker, payload in samples.items():
        fields = pb._NORMALIZERS[broker](payload)
        assert fields is not None, broker
        assert fields["order_status"] == "complete", broker
        assert fields["action"] == "BUY", broker
        assert fields["exchange"] == "NSE", (broker, fields["exchange"])


def test_dhan_postback_fno_exchange_mapping():
    import blueprints.postback as pb

    fields = pb._NORMALIZERS["dhan"]({
        "orderId": "9", "orderStatus": "PENDING", "tradingSymbol": "NIFTY-FUT",
        "exchangeSegment": "NSE_FNO", "transactionType": "SELL", "quantity": 65,
        "filled_qty": 0, "orderType": "STOP_LOSS", "productType": "MARGIN",
    })
    assert fields["exchange"] == "NFO"
    assert fields["pricetype"] == "SL"
    assert fields["product"] == "NRML"
    assert fields["order_status"] == "open"
