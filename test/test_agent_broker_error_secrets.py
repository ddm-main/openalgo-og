"""A broker error passed to the agent's model carries none of the account's secrets."""

import pytest

import database.auth_db as auth_db
from services.agent.tools import base

KEY = "openalgokey-abcdef123456"
SESSION = "zerodhakey99:accesstokenxyz1"
FEED = "feedtoken-55512"


@pytest.fixture
def toolkit(monkeypatch):
    monkeypatch.setattr(
        auth_db, "get_auth_token_broker", lambda *_a, **_k: (SESSION, FEED, "zerodha")
    )
    kit = object.__new__(base.OpenAlgoToolkit)
    kit.api_key = KEY
    return kit


@pytest.mark.parametrize("secret", [KEY, SESSION, "accesstokenxyz1", FEED])
def test_a_broker_error_repeats_no_secret(toolkit, secret):
    detail = toolkit.safe_detail({"status": "error", "message": f"Refused for {secret} today"})
    assert secret not in detail
    assert detail.startswith("Refused for ")
    assert detail.endswith(" today")


def test_an_ordinary_error_is_passed_on_whole(toolkit):
    message = "Insufficient funds. Required 5000, available 200"
    assert toolkit.safe_detail({"message": message}) == message


def test_an_error_while_logged_out_still_hides_the_key(toolkit, monkeypatch):
    monkeypatch.setattr(auth_db, "get_auth_token_broker", lambda *_a, **_k: (None, None, None))
    assert KEY not in toolkit.safe_detail({"message": f"Bad key {KEY}"})


def test_an_error_that_cannot_be_checked_is_left_out(toolkit, monkeypatch):
    def unreadable(*_args, **_kwargs):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(auth_db, "get_auth_token_broker", unreadable)
    assert toolkit.safe_detail({"message": f"Refused {SESSION}"}) == base.UNCHECKED_DETAIL
