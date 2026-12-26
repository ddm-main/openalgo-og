"""The login and settings routes that must always answer with a redirect, never a server error."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

import pytest
from flask import Flask

import blueprints.analyzer as analyzer
import blueprints.auth as auth
import blueprints.sandbox as sandbox


def _app() -> Flask:
    app = Flask(__name__)
    app.secret_key = "test-secret"  # noqa: S105 - signs this test's own cookies
    app.register_blueprint(auth.auth_bp)
    return app


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize(
    ("session_values", "target"), [({}, "/login"), ({"user": "trader"}, "/broker")]
)
def test_broker_entry_redirects_for_every_method(
    method: str, session_values: dict[str, str], target: str
) -> None:
    client = _app().test_client()
    with client.session_transaction() as session:
        session.update(session_values)

    response = getattr(client, method)("/auth/broker")

    assert response.status_code == 302
    assert response.headers["Location"] == target


@pytest.mark.parametrize(
    ("module", "view", "read"),
    [
        (analyzer, analyzer.analyzer, "get_analyzer_stats"),
        (sandbox, sandbox.sandbox_config, "get_all_configs"),
    ],
)
def test_page_that_cannot_load_returns_to_the_dashboard(
    monkeypatch: pytest.MonkeyPatch, module: Any, view: Callable[..., Any], read: str
) -> None:
    def unreadable(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(module, read, unreadable)
    with _app().test_request_context("/"):
        response = inspect.unwrap(view)()

    assert response.status_code == 302
    assert response.headers["Location"] == "/dashboard"
