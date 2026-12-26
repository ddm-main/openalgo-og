"""The server settings page shows what was saved, before and after the restart it needs."""

import pytest
from flask import Flask

from blueprints import broker_credentials


@pytest.fixture
def read(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    monkeypatch.setattr(broker_credentials, "get_env_path", lambda: str(env_file))
    monkeypatch.setenv("WEBHOOK_URL", "https://running.example.com")
    view = broker_credentials.get_credentials.__wrapped__

    def run(text):
        env_file.write_text(text, encoding="utf-8")
        with Flask(__name__).test_request_context():
            return view().get_json()["data"]

    return run


def test_a_saved_setting_is_shown_before_the_restart(read):
    data = read("WEBHOOK_URL = 'https://saved.example.com'\nNGROK_ALLOW = 'TRUE'\n")
    assert data["webhook_url"] == "https://saved.example.com"
    assert data["ngrok_allow"] is True


def test_a_cleared_setting_is_shown_as_empty(read):
    assert read("WEBHOOK_URL = ''\n")["webhook_url"] == ""


def test_a_setting_the_file_does_not_name_shows_the_running_value(read):
    assert read("NGROK_ALLOW = 'FALSE'\n")["webhook_url"] == "https://running.example.com"
