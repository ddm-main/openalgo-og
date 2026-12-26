"""The alert gateway passes alerts on and shows the internet nothing else."""

import http.client
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from utils import ngrok_manager, webhook_gateway


@pytest.fixture
def app():
    """A stand-in for OpenAlgo that records what reaches it."""

    class Server(ThreadingHTTPServer):
        seen: list

    class App(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            server.seen.append((self.path, body, dict(self.headers)))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Set-Cookie", "session=secret")
            self.end_headers()
            self.wfile.write(b'{"status": "success"}')

        def log_message(self, *args):
            pass

    server = Server(("127.0.0.1", 0), App)
    server.seen = []
    thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(5)


@pytest.fixture
def port(app):
    port = webhook_gateway.start_gateway(app.server_port, 0)
    yield port
    webhook_gateway.stop_gateway()


def _send(port, path, method="POST", body=b"{}", headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        reply = connection.getresponse()
        return reply.status, reply.read(), reply.headers
    finally:
        connection.close()


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/placeorder",
        "/api/v1/placesmartorder",
        "/chartink/webhook/0b1c-22",
        "/strategy/webhook/tok_en-1",
        "/agent/webhook/tok_en-1",
        "/flow/webhook/token",
        "/flow/webhook/token/NIFTY28MAR2420800CE",
        "/flow/webhook/token?secret=abc",
    ],
)
def test_an_alert_reaches_openalgo_unchanged(app, port, path):
    status, body, headers = _send(port, path, body=b'{"symbol": "SBIN"}')
    assert (status, body) == (200, b'{"status": "success"}')
    assert [(seen[0], seen[1]) for seen in app.seen] == [(path, b'{"symbol": "SBIN"}')]
    assert "Set-Cookie" not in headers


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/auth/login",
        "/auth/broker/login",
        "/admin/api/backups",
        "/api/v1/funds",
        "/api/v1/closeposition",
        "/api/v1/placeorder/../funds",
        "/flow/webhook/..%2f..%2fauth",
        "/flow/webhook/../../auth/login",
        "/flow/api/workflows/1/webhook/enable",
        "http://127.0.0.1/auth/login",
        "//auth/login",
    ],
)
def test_everything_else_is_refused_without_reaching_openalgo(app, port, path):
    assert _send(port, path)[0] == 404
    assert app.seen == []


def test_a_get_of_an_alert_address_is_refused(app, port):
    assert _send(port, "/api/v1/placeorder", method="GET")[0] == 404
    assert app.seen == []


def test_a_cookie_is_never_passed_on(app, port):
    _send(port, "/api/v1/placeorder", headers={"Cookie": "session=stolen", "Host": "evil"})
    sent = app.seen[0][2]
    assert "Cookie" not in sent
    assert sent["Host"].startswith("127.0.0.1")


def test_an_alert_over_the_size_limit_is_refused(app, port):
    limit = webhook_gateway.MAX_BODY_BYTES
    assert _send(port, "/api/v1/placeorder", body=b"x" * limit)[0] == 200
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.putrequest("POST", "/api/v1/placeorder")
    connection.putheader("Content-Length", str(limit + 1))
    connection.endheaders()
    assert connection.getresponse().status == 413
    connection.close()
    assert len(app.seen) == 1


def test_idle_connections_past_the_limit_are_closed(app, port, monkeypatch):
    held = [
        socket.create_connection(("127.0.0.1", port), timeout=10)
        for _ in range(webhook_gateway.MAX_AT_ONCE)
    ]
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as extra:
            assert extra.recv(1) == b""
    finally:
        for connection in held:
            connection.close()


def test_an_alert_openalgo_cannot_take_says_to_check_before_resending(port, app):
    app.shutdown()
    app.server_close()
    status, body, _ = _send(port, "/api/v1/placeorder")
    assert status == 502
    assert b"Check its order book" in body


class _Tunnels:
    def __init__(self):
        self.opened = []

    def connect(self, port, **options):
        self.opened.append((port, options))
        return type("Tunnel", (), {"public_url": "https://mine.ngrok-free.dev"})()

    def kill(self):
        pass


def test_ngrok_publishes_the_gateway_and_never_openalgo(app, monkeypatch):
    import pyngrok.ngrok

    tunnels = _Tunnels()
    monkeypatch.setattr(pyngrok, "ngrok", tunnels)
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    monkeypatch.setattr(ngrok_manager, "_ngrok_tunnel", None)
    monkeypatch.setenv("NGROK_ALLOW", "TRUE")
    monkeypatch.setenv("WEBHOOK_URL", "https://mine.ngrok-free.dev")
    monkeypatch.setenv("WEBHOOK_GATEWAY_PORT", "0")
    try:
        ngrok_manager.start_ngrok_tunnel(app.server_port)
        (opened, options) = tunnels.opened[0]
        assert opened != app.server_port
        assert options == {"domain": "mine.ngrok-free.dev"}
    finally:
        webhook_gateway.stop_gateway()


def test_no_tunnel_opens_when_the_gateway_cannot_start(app, monkeypatch):
    import pyngrok.ngrok

    tunnels = _Tunnels()
    monkeypatch.setattr(pyngrok, "ngrok", tunnels)
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    monkeypatch.setenv("NGROK_ALLOW", "TRUE")
    monkeypatch.setenv("WEBHOOK_URL", "https://mine.ngrok-free.dev")
    # The port the stand-in app already holds.
    monkeypatch.setenv("WEBHOOK_GATEWAY_PORT", str(app.server_port))
    assert ngrok_manager.start_ngrok_tunnel(app.server_port) is None
    assert tunnels.opened == []


def test_webhook_links_use_the_public_address_when_one_is_set(monkeypatch):
    monkeypatch.setenv("HOST_SERVER", "http://127.0.0.1:8080")
    monkeypatch.delenv("WEBHOOK_URL", raising=False)
    assert webhook_gateway.build_webhook_url("/x") == "http://127.0.0.1:8080/x"
    monkeypatch.setenv("WEBHOOK_URL", "https://mine.ngrok-free.dev/")
    assert webhook_gateway.build_webhook_url("/x") == "https://mine.ngrok-free.dev/x"


@pytest.mark.parametrize(
    "value,accepted",
    [
        ("https://mine.ngrok-free.dev", True),
        ("https://mine.ngrok-free.dev/", True),
        ("http://mine.ngrok-free.dev", False),
        ("https://127.0.0.1:8080", False),
        ("https://localhost", False),
        ("https://mine.ngrok-free.dev/flow", False),
    ],
)
def test_the_webhook_address_is_an_https_domain(value, accepted):
    from blueprints.broker_credentials import _is_webhook_address

    assert _is_webhook_address(value) is accepted
