"""Keeps a browser signed in to OpenAlgo, and knows which broker needs only its code."""

from __future__ import annotations

import os
from typing import Any

from flask import Response, current_app, make_response, request, session

from database import auth_db, saved_sign_in_db
from database.user_db import find_user_by_exact_username
from utils.broker_keys import enabled_brokers
from utils.broker_login import SAVED_SIGN_IN_FIELDS
from utils.broker_switch import previous_broker
from utils.session import mark_signed_in

#: Only the sign-in and sign-out routes receive the cookie.
_PATH = "/auth"


def _cookie_name() -> str:
    # Two copies on one computer share a host name, so each has its own cookie, as for the session.
    return os.getenv("SESSION_COOKIE_NAME", "session") + "_remember"


def is_offered() -> bool:
    """Whether this browser holds a token worth trying."""
    return bool(request.cookies.get(_cookie_name()))


def keep(answer: Any, username: str) -> Response:
    """Add the cookie that keeps this browser signed in to the answer of a sign-in."""
    response = make_response(answer)
    token = saved_sign_in_db.remember_device(username)
    if token is not None:
        response.set_cookie(
            _cookie_name(),
            token,
            max_age=saved_sign_in_db.REMEMBERED_FOR,
            path=_PATH,
            httponly=True,
            secure=bool(current_app.config.get("SESSION_COOKIE_SECURE")),
            samesite="Strict",
        )
    return response


def drop(answer: Any) -> Response:
    """Forget this browser."""
    response = make_response(answer)
    token = request.cookies.get(_cookie_name())
    if token:
        saved_sign_in_db.forget_device(token)
        response.delete_cookie(_cookie_name(), path=_PATH)
    return response


def sign_in() -> str | None:
    """Sign this browser in by its cookie.

    A logout, a password change and a reset are recorded under the same lock, so one of them is
    either seen here or comes after this sign-in and ends it.

    Returns:
        The user, or None when a password is needed.
    """
    token = request.cookies.get(_cookie_name())
    found = saved_sign_in_db.remembered(token) if token else None
    if found is None:
        return None
    username, since = found
    if find_user_by_exact_username(username) is None:
        return None
    with auth_db.auth_commit_guard():
        if auth_db.signed_out_since(username, since):
            return None
        session.clear()
        session["user"] = username
        mark_signed_in()
    return username


def code_only_broker(username: str) -> str | None:
    """The broker used last, when its saved details leave only the code to ask for."""
    broker = previous_broker(username)
    if broker is None or broker not in SAVED_SIGN_IN_FIELDS or broker not in enabled_brokers():
        return None
    if saved_sign_in_db.get_sign_in(broker) is None:
        return None
    return str(broker)
