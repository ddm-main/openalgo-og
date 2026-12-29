"""Staying signed in, and signing in to a broker with only its code."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from flask.testing import FlaskClient
from test_broker_keys import (  # noqa: F401 - the fixtures these tests ask for
    ENV_ZERODHA,
    USER,
    _app,
    _nothing_runs,
    _signed_in,
    completed,
    environment,
    stores,
)

import blueprints.auth as auth_views
from blueprints import brlogin
from database import auth_db, saved_sign_in_db
from database import broker_keys_db as keys_db
from services import remembered_sign_in

pytestmark = pytest.mark.usefixtures("rollover_half_a_day_away")

COOKIE = "session_remember"
KOTAK = {"mobile": "9000000001", "mpin": "112233", "totp": "654321"}
KOTAK_ENV = {
    **ENV_ZERODHA,
    "REDIRECT_URL": "http://127.0.0.1:5000/kotak/callback",
}


@pytest.fixture
def world(
    stores: Any,  # noqa: F811
    environment: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Any:
    """An install whose broker is Kotak, one user, and nothing of the network."""
    environment.write(KOTAK_ENV)
    monkeypatch.setenv("VALID_BROKERS", "kotak,angel,zerodha")
    monkeypatch.delenv("SESSION_COOKIE_NAME", raising=False)
    user = SimpleNamespace(is_totp_required_for=lambda _use: False, verify_totp="123456".__eq__)
    find: Callable[[str], Any] = lambda name: user if name == USER else None  # noqa: E731
    monkeypatch.setattr(auth_views, "find_user_by_username", lambda: user)
    monkeypatch.setattr(auth_views, "find_user_by_exact_username", find)
    monkeypatch.setattr(remembered_sign_in, "find_user_by_exact_username", find)
    monkeypatch.setattr(auth_views, "authenticate_user", lambda _name, word: word == "right")
    monkeypatch.setattr(auth_views, "_try_resume_broker_session", lambda _name: None)
    monkeypatch.setattr(auth_views.socketio, "emit", lambda *_a, **_k: None)
    monkeypatch.setattr(auth_views.limiter, "enabled", False)
    return SimpleNamespace(user=user, stores=stores, app=_app())


def sign_in(client: FlaskClient, **extra: str) -> Any:
    return client.post("/auth/login", data={"username": USER, "password": "right", **extra})


def closed(client: FlaskClient) -> None:
    """The browser was closed, or the day's sign-in ended: only the lasting cookie is left."""
    client.delete_cookie("session")


def token_of(client: FlaskClient) -> str:
    cookie = client.get_cookie(COOKIE, path="/auth")
    assert cookie is not None
    return cookie.value


# --- Staying signed in ----------------------------------------------------------


def test_a_browser_that_was_not_asked_to_does_not_stay_signed_in(world: Any) -> None:
    client = world.app.test_client()
    assert sign_in(client).status_code == 200
    assert client.get_cookie(COOKIE, path="/auth") is None
    closed(client)
    assert client.get("/auth/check-setup").json["remembered"] is False
    assert client.post("/auth/login/remembered").status_code == 401


def test_a_remembered_browser_signs_in_without_the_password(world: Any) -> None:
    client = world.app.test_client()
    answer = sign_in(client, remember="1")
    cookie = answer.headers["Set-Cookie"] + str(answer.headers.getlist("Set-Cookie"))
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Path=/auth" in cookie
    closed(client)
    assert client.get("/auth/check-setup").json["remembered"] is True
    assert client.post("/auth/login/remembered").json == {"status": "success"}
    with client.session_transaction() as session:
        assert session["user"] == USER
        assert not session.get("logged_in")


def test_only_the_digest_is_stored(world: Any) -> None:
    client = world.app.test_client()
    sign_in(client, remember="1")
    (row,) = world.stores.keys.query(saved_sign_in_db.RememberedDevice).all()
    assert token_of(client) not in (row.token_hash, row.username)
    assert len(row.token_hash) == 64


@pytest.mark.parametrize("ended", ["revoke_all_sessions", "revoke_pre_broker_sessions"])
def test_a_logout_anywhere_ends_it(world: Any, ended: str) -> None:
    client = world.app.test_client()
    sign_in(client, remember="1")
    closed(client)
    getattr(auth_db, ended)(USER)
    assert client.post("/auth/login/remembered").status_code == 401
    assert client.get_cookie(COOKIE, path="/auth") is None


def test_logging_out_forgets_the_browser(world: Any) -> None:
    client = world.app.test_client()
    sign_in(client, remember="1")
    token = token_of(client)
    client.post("/auth/logout")
    assert client.get_cookie(COOKIE, path="/auth") is None
    client.set_cookie(COOKIE, token, path="/auth")
    assert client.post("/auth/login/remembered").status_code == 401


def test_it_asks_for_the_password_when_the_logouts_cannot_be_read(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = world.app.test_client()
    sign_in(client, remember="1")
    closed(client)
    monkeypatch.setattr(auth_db, "_revocations", lambda _name: auth_db.MISSING)
    assert client.post("/auth/login/remembered").status_code == 401


@pytest.mark.parametrize(("days", "code"), [(29, 200), (30, 401)])
def test_it_ends_after_thirty_days(world: Any, days: int, code: int) -> None:
    client = world.app.test_client()
    sign_in(client, remember="1")
    closed(client)
    (row,) = world.stores.keys.query(saved_sign_in_db.RememberedDevice).all()
    row.created_at -= timedelta(days=days)
    world.stores.keys.commit()
    assert client.post("/auth/login/remembered").status_code == code


@pytest.mark.parametrize("token", ["", "made-up"])
def test_a_token_nobody_was_given_is_refused(world: Any, token: str) -> None:
    client = world.app.test_client()
    client.set_cookie(COOKIE, token, path="/auth")
    assert client.post("/auth/login/remembered").status_code == 401


def test_a_removed_user_is_not_signed_in(world: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client = world.app.test_client()
    sign_in(client, remember="1")
    closed(client)
    monkeypatch.setattr(remembered_sign_in, "find_user_by_exact_username", lambda _name: None)
    assert client.post("/auth/login/remembered").status_code == 401


def test_with_a_second_factor_the_browser_is_remembered_only_after_it(world: Any) -> None:
    world.user.is_totp_required_for = lambda _use: True
    client = world.app.test_client()
    assert sign_in(client, remember="1").json["status"] == "totp_required"
    assert client.get_cookie(COOKIE, path="/auth") is None
    assert client.post("/auth/login/totp", json={"totp_code": "000000"}).status_code == 401
    assert client.get_cookie(COOKIE, path="/auth") is None
    assert client.post("/auth/login/totp", json={"totp_code": "123456"}).status_code == 200
    assert token_of(client)


# --- Only the broker's code -------------------------------------------------------


@pytest.fixture
def kotak(world: Any, monkeypatch: pytest.MonkeyPatch, completed: list[Any]) -> list[Any]:  # noqa: F811
    """Kotak's sign-in, recording what it was sent. The code 000000 is refused."""
    sent: list[Any] = []

    def authenticate(mobile: str, totp: str, mpin: str) -> tuple[str | None, str | None]:
        sent.append((mobile, mpin, totp))
        return (None, "Wrong code") if totp == "000000" else ("token", None)

    world.app.broker_auth_functions = {"kotak_auth": authenticate}
    monkeypatch.setattr(remembered_sign_in, "previous_broker", lambda _name: "kotak")
    return sent


def log_in(client: FlaskClient, form: dict[str, str]) -> Any:
    assert client.post("/auth/broker/login", json={"broker": "kotak"}).status_code == 200
    return client.post("/kotak/callback", data=form, headers={"Accept": "application/json"})


def test_saved_details_leave_only_the_code(world: Any, kotak: list[Any]) -> None:
    client = _signed_in(world.app)
    log_in(client, {**KOTAK, "remember": "1"})
    assert client.get("/auth/broker/saved").json == {
        "status": "success",
        "brokers": ["kotak"],
        "last": "kotak",
    }
    log_in(client, {"use_saved": "1", "totp": "777777"})
    assert kotak == [("9000000001", "112233", "654321"), ("9000000001", "112233", "777777")]
    fresh = world.app.test_client()
    assert sign_in(fresh).json["redirect"] == "/broker/kotak/totp"


def test_details_are_saved_only_when_asked_and_accepted(world: Any, kotak: list[Any]) -> None:
    client = _signed_in(world.app)
    log_in(client, KOTAK)
    assert saved_sign_in_db.get_sign_in("kotak") is None
    log_in(client, {**KOTAK, "totp": "000000", "remember": "1"})
    assert len(kotak) == 2
    assert saved_sign_in_db.get_sign_in("kotak") is None
    assert client.get("/auth/broker/saved").json["last"] is None


def test_details_are_not_saved_when_openalgo_refuses_the_login(
    world: Any, kotak: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(brlogin, "handle_auth_success", lambda *_a, **_k: ("refused", 409))
    log_in(_signed_in(world.app), {**KOTAK, "remember": "1"})
    assert len(kotak) == 1
    assert saved_sign_in_db.get_sign_in("kotak") is None


def test_forgetting_the_broker_forgets_its_details(world: Any) -> None:
    client = _signed_in(world.app)
    saved_sign_in_db.save_sign_in("angel", {"userid": "A1", "pin": "1"})
    keys_db.save_broker_keys("angel", {"api_key": "k"}, None)
    answer = client.delete("/api/broker/credentials/angel")
    assert (answer.status_code, saved_sign_in_db.get_sign_in("angel")) == (200, None)


def test_the_code_is_never_stored_and_the_rest_is_encrypted(world: Any, kotak: list[Any]) -> None:
    log_in(_signed_in(world.app), {**KOTAK, "remember": "1"})
    assert saved_sign_in_db.get_sign_in("kotak") == {"mobile": "9000000001", "mpin": "112233"}
    (row,) = world.stores.keys.query(saved_sign_in_db.BrokerSignIn).all()
    assert "9000000001" not in row.details and "112233" not in row.details


def test_details_moved_to_another_broker_are_not_read(world: Any) -> None:
    saved_sign_in_db.save_sign_in("kotak", {"mobile": "9", "mpin": "1"})
    (row,) = world.stores.keys.query(saved_sign_in_db.BrokerSignIn).all()
    row.broker = "angel"
    world.stores.keys.commit()
    assert saved_sign_in_db.get_sign_in("angel") is None


def test_missing_saved_details_are_asked_for_again(world: Any, kotak: list[Any]) -> None:
    answer = log_in(_signed_in(world.app), {"use_saved": "1", "totp": "777777"})
    assert (answer.status_code, answer.json["message"]) == (
        400,
        "Your saved details could not be read. Enter them again.",
    )
    assert kotak == []


def test_saved_details_can_be_forgotten(world: Any) -> None:
    client = _signed_in(world.app)
    saved_sign_in_db.save_sign_in("kotak", {"mobile": "9", "mpin": "1"})
    for wrong in ({}, {"broker": "fyers"}, {"broker": 1}, ["kotak"]):
        assert client.post("/auth/broker/saved/forget", json=wrong).status_code == 400
    assert saved_sign_in_db.get_sign_in("kotak") is not None
    assert client.post("/auth/broker/saved/forget", json={"broker": "kotak"}).status_code == 200
    assert saved_sign_in_db.get_sign_in("kotak") is None


def test_nothing_is_told_or_changed_without_a_sign_in(world: Any) -> None:
    saved_sign_in_db.save_sign_in("kotak", {"mobile": "9", "mpin": "1"})
    client = world.app.test_client()
    assert client.get("/auth/broker/saved").status_code == 401
    assert client.post("/auth/broker/saved/forget", json={"broker": "kotak"}).status_code == 401
    assert saved_sign_in_db.get_sign_in("kotak") is not None
