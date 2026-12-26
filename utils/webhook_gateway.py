"""The only part of OpenAlgo an alert service on the internet needs to reach.

TradingView, GoCharting and Chartink post alerts from their own servers, so
OpenAlgo needs a public address. Pointing a tunnel at OpenAlgo itself would also
publish the sign-in page, the dashboard and the rest of the API. A tunnel points
at this instead: a small server on this computer that passes on a POST to an
alert address and answers 404 to everything else.

``WEBHOOK_URL`` in ``.env`` is the public address, and turns the gateway on.
``HOST_SERVER`` stays the address the trader opens, because an https one makes
the session cookie https-only and signs out a browser on http://127.0.0.1.
"""

from __future__ import annotations

import http.client
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

from utils.config import build_external_url
from utils.logging import get_logger

logger = get_logger(__name__)

DEFAULT_PORT = 8180
MAX_BODY_BYTES = 64 * 1024
MAX_AT_ONCE = 16
CLIENT_TIMEOUT_S = 10
#: A strategy webhook answers after its orders are sent, so this is a broker's time, not ours.
APP_TIMEOUT_S = 60

_SEGMENT = r"[A-Za-z0-9_.~&%-]{1,128}"
_ALERT_PATH = re.compile(
    rf"/api/v1/(?:placeorder|placesmartorder)/?"
    rf"|/(?:chartink|strategy|agent)/webhook/{_SEGMENT}"
    rf"|/flow/webhook/{_SEGMENT}(?:/{_SEGMENT})?"
)
_PASSED_ON = ("Content-Type", "User-Agent", "X-Forwarded-For")


def webhook_url() -> str:
    """The public address alerts are sent to, or an empty string when none is set."""
    return (os.getenv("WEBHOOK_URL") or "").strip().rstrip("/")


def build_webhook_url(path: str) -> str:
    """The full address an outside service posts to for ``path``."""
    public = webhook_url()
    return f"{public}{path}" if public else build_external_url(path)


def is_alert_path(target: str) -> bool:
    """Whether a request target is one of the addresses alerts are sent to."""
    path = target.partition("?")[0]
    return bool(_ALERT_PATH.fullmatch(path)) and ".." not in path and "%2f" not in path.lower()


class _Handler(BaseHTTPRequestHandler):
    server: _Gateway
    timeout = CLIENT_TIMEOUT_S
    server_version = "Alerts"
    sys_version = ""

    def _answer(self, status: int, body: bytes, kind: str = "application/json") -> None:
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def _refuse(self, status: int, message: str) -> None:
        self._answer(status, f'{{"status": "error", "message": "{message}"}}'.encode())

    def do_GET(self) -> None:
        self._refuse(404, "Nothing here.")

    def do_POST(self) -> None:
        if not is_alert_path(self.path):
            self._refuse(404, "Nothing here.")
            return
        length = self.headers.get("Content-Length", "")
        if not (length.isascii() and length.isdigit()) or self.headers.get("Transfer-Encoding"):
            self._refuse(411, "Send the alert with its length.")
            return
        if int(length) > MAX_BODY_BYTES:
            self._refuse(413, "This alert is too long.")
            return
        body = self.rfile.read(int(length))
        if len(body) != int(length):
            self._refuse(400, "The alert arrived cut off.")
            return
        self._pass_on(body)

    def _pass_on(self, body: bytes) -> None:
        headers = {name: self.headers[name] for name in _PASSED_ON if self.headers.get(name)}
        app = http.client.HTTPConnection("127.0.0.1", self.server.app_port, timeout=APP_TIMEOUT_S)
        try:
            app.request("POST", self.path, body=body, headers=headers)
            reply = app.getresponse()
            answer = reply.read()
        except (OSError, http.client.HTTPException):
            logger.exception("An alert could not be passed on to OpenAlgo")
            self._refuse(502, "OpenAlgo did not answer. Check its order book before sending again.")
            return
        finally:
            app.close()
        self._answer(reply.status, answer, reply.getheader("Content-Type") or "application/json")

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - the base class names it
        # The default line holds the request path, and a webhook's path is its password.
        logger.debug("Alert gateway answered %s", args[1] if len(args) > 1 else "")


class _Gateway(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, app_port: int) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.app_port = app_port
        self._slots = threading.BoundedSemaphore(MAX_AT_ONCE)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._slots.acquire(blocking=False):
            logger.warning(
                "Alert gateway is full: %s alerts are already being handled", MAX_AT_ONCE
            )
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def handle_error(self, request: Any, client_address: Any) -> None:
        logger.exception("Alert gateway: a connection failed")


_gateway: _Gateway | None = None
_lock = threading.Lock()


def start_gateway(app_port: int, port: int | None = None) -> int | None:
    """Start the gateway once and return its port, or None when it could not start."""
    global _gateway
    with _lock:
        if _gateway is None:
            try:
                if port is None:
                    port = int(os.getenv("WEBHOOK_GATEWAY_PORT") or DEFAULT_PORT)
                _gateway = _Gateway(port, app_port)
            except (OSError, ValueError, OverflowError):
                logger.exception(
                    "The alert gateway could not start on port %s, so no alert can arrive. Set "
                    "WEBHOOK_GATEWAY_PORT in .env to a free port and restart OpenAlgo",
                    port or os.getenv("WEBHOOK_GATEWAY_PORT"),
                )
                return None
            threading.Thread(
                target=_gateway.serve_forever, name="AlertGateway", daemon=True
            ).start()
            logger.info("Alert gateway is on at port %s", _gateway.server_port)
        return _gateway.server_port


def stop_gateway() -> None:
    """Stop the gateway and free its port."""
    global _gateway
    with _lock:
        gateway, _gateway = _gateway, None
    if gateway:
        gateway.shutdown()
        gateway.server_close()


def webhook_domain() -> str:
    """The host in ``WEBHOOK_URL``, which is the domain a tunnel has to claim."""
    return urlsplit(webhook_url()).netloc
