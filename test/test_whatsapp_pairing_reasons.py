"""Pairing that cannot reach WhatsApp says so, instead of waiting five minutes in silence."""

import types

import pytest

from services import whatsapp_bot_service as wbs


class Silent:
    """A client whose connection never brings a QR."""

    def __init__(self, path):
        self.closed = False

    def on_qr(self, handler):
        self.qr = handler
        return handler

    def on_pair_code(self, handler):
        return handler

    def connect(self, phone=None):
        pass

    def is_connected(self):
        return False

    def disconnect(self):
        self.closed = True


@pytest.fixture
def emitted():
    return []


@pytest.fixture
def pair(monkeypatch, tmp_path, emitted):
    def run(client_class):
        monkeypatch.setattr(wbs, "PAIR_ANSWER_TIMEOUT_S", 0.0)
        wars = types.SimpleNamespace(
            WhatsApp=client_class, qr_to_data_url=lambda code: f"data:{code}"
        )
        monkeypatch.setattr(wbs, "_import_wars", lambda: wars)
        service = wbs.WhatsAppBotService()
        monkeypatch.setattr(service, "_emit", lambda event, payload: emitted.append(event))
        service._pair_state["status"] = "starting"
        service._run_pair(str(tmp_path / "pair.db"), None)
        return service

    return run


def test_no_answer_from_whatsapp_is_reported_with_what_to_check(pair, emitted):
    service = pair(Silent)
    state = service.get_pair_state()
    assert state["status"] == "failed"
    assert "internet connection" in state["error"]
    assert emitted[-1] == "whatsapp_pair_status"


def test_once_a_qr_is_shown_the_trader_has_the_whole_scan_time(pair, monkeypatch):
    class Shown(Silent):
        checks = 0

        def connect(self, phone=None):
            self.qr("code")

        def is_connected(self):
            Shown.checks += 1
            return Shown.checks > 2

    finished = []
    monkeypatch.setattr(wbs.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(
        wbs.WhatsAppBotService, "_finalize_pair", lambda self, *args: finished.append(True)
    )
    service = pair(Shown)
    assert finished == [True]
    assert service.get_pair_state()["status"] == "awaiting_scan"


def test_a_crash_never_shows_its_own_text(pair):
    class Broken(Silent):
        def connect(self, phone=None):
            raise RuntimeError("tokio: os error 54")

    assert pair(Broken).get_pair_state()["error"] == wbs.PAIR_FAILED
