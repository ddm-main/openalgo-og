"""What /python accepts when a strategy is uploaded or scheduled.

A strategy runs inside its exchange's session, so it needs a start time and a
stop time, and an exchange OpenAlgo offers. A schedule without either, or for
an exchange that is not offered, is refused with the reason and creates no job.

Run inside the project root:
    uv run pytest test/test_python_strategy_schedule_route.py -v
"""

import os
import sys
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")


@pytest.fixture()
def ps():
    from blueprints import python_strategy as module

    module.STRATEGY_CONFIGS.clear()
    module.RUNNING_STRATEGIES.clear()
    yield module
    module.STRATEGY_CONFIGS.clear()
    module.RUNNING_STRATEGIES.clear()


class FakeScheduler:
    """Records the jobs schedule_strategy creates, without running any."""

    def __init__(self):
        self.jobs = {}

    def get_job(self, job_id):
        return self.jobs.get(job_id)

    def remove_job(self, job_id):
        self.jobs.pop(job_id, None)

    def add_job(self, func=None, trigger=None, id=None, replace_existing=False):
        self.jobs[id] = trigger


def _schedule_request(ps, payload, config):
    from flask import Flask

    ps.STRATEGY_CONFIGS["c"] = {"user_id": "u", "is_running": False, **config}
    app = Flask(__name__)
    app.secret_key = "test"
    with app.test_request_context("/python/schedule/c", method="POST", json=payload):
        from flask import session

        session["user"] = "u"
        response = ps.schedule_strategy_route.__wrapped__("c")
    body, code = response if isinstance(response, tuple) else (response, 200)
    return body.get_json(), code


def test_a_schedule_with_equal_times_is_saved(ps, monkeypatch):
    scheduler = FakeScheduler()
    monkeypatch.setattr(ps, "SCHEDULER", scheduler)
    monkeypatch.setattr(ps, "save_configs", lambda: None)

    body, code = _schedule_request(
        ps,
        {"start_time": "09:15", "stop_time": "09:15", "days": ["mon"], "exchange": "NSE"},
        {"exchange": "NSE"},
    )

    assert code == 200, body
    assert {"start_c", "stop_c"} <= set(scheduler.jobs)


@pytest.mark.parametrize("stop_time", ["", None])
def test_a_schedule_without_a_stop_time_is_refused(ps, monkeypatch, stop_time):
    scheduler = FakeScheduler()
    monkeypatch.setattr(ps, "SCHEDULER", scheduler)
    monkeypatch.setattr(ps, "save_configs", lambda: None)

    body, code = _schedule_request(
        ps,
        {"start_time": "09:15", "stop_time": stop_time, "days": ["mon"], "exchange": "NSE"},
        {"exchange": "NSE"},
    )

    assert code == 400
    assert body["message"] == "Stop time is required"
    assert scheduler.jobs == {}


def test_a_schedule_for_an_exchange_that_is_not_offered_is_refused(ps, monkeypatch):
    """It is never quietly run on NSE's hours instead."""
    scheduler = FakeScheduler()
    monkeypatch.setattr(ps, "SCHEDULER", scheduler)
    monkeypatch.setattr(ps, "save_configs", lambda: None)

    body, code = _schedule_request(
        ps,
        {"start_time": "09:15", "stop_time": "15:30", "days": ["mon"], "exchange": "CRYPTO"},
        {"exchange": "MCX"},
    )

    assert code == 400
    assert body["message"].startswith("CRYPTO is not an exchange a strategy can run on.")
    assert ps.STRATEGY_CONFIGS["c"]["exchange"] == "MCX"
    assert scheduler.jobs == {}


def test_the_exchange_list_offers_the_calendars_exchanges(ps):
    from flask import Flask

    with (
        patch.object(ps, "get_all_market_timings", return_value=[]),
        Flask(__name__).test_request_context("/python/api/exchanges"),
    ):
        body = ps.api_get_exchanges.__wrapped__().get_json()

    offered = [item["value"] for item in body["exchanges"]]
    assert offered == ["NSE", "BSE", "NFO", "BFO", "CDS", "BCD", "MCX", "NCO"]
    assert body["default"] == "NSE"


def _upload(ps, exchange):
    import io

    from flask import Flask, session

    app = Flask(__name__)
    app.secret_key = "test"
    data = {
        "strategy_name": "bot",
        "exchange": exchange,
        "strategy_file": (io.BytesIO(b"print(1)"), "bot.py"),
    }
    with app.test_request_context(
        "/python/new", method="POST", data=data, content_type="multipart/form-data"
    ):
        session["user"] = "u"
        response = ps.new_strategy.__wrapped__()
    body, code = response if isinstance(response, tuple) else (response, 200)
    return body.get_json(), code


def test_an_upload_without_times_runs_nine_to_four(ps, monkeypatch, tmp_path):
    scheduler = FakeScheduler()
    monkeypatch.setattr(ps, "SCHEDULER", scheduler)
    monkeypatch.setattr(ps, "save_configs", lambda: None)
    monkeypatch.setattr(ps, "STRATEGIES_DIR", tmp_path)

    body, code = _upload(ps, "NSE")

    assert (code, body["status"]) == (200, "success")
    (strategy_id,) = ps.STRATEGY_CONFIGS
    config = ps.STRATEGY_CONFIGS[strategy_id]
    assert (config["schedule_start"], config["schedule_stop"]) == ("09:00", "16:00")
    assert {f"start_{strategy_id}", f"stop_{strategy_id}"} <= set(scheduler.jobs)


def test_an_upload_for_an_exchange_that_is_not_offered_is_refused(ps, monkeypatch, tmp_path):
    monkeypatch.setattr(ps, "STRATEGIES_DIR", tmp_path)

    body, code = _upload(ps, "CRYPTO")

    assert code == 400
    assert body["message"].startswith("CRYPTO is not an exchange a strategy can run on.")
    assert ps.STRATEGY_CONFIGS == {}
    assert list(tmp_path.iterdir()) == []
