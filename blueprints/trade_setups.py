"""Saved trade setups and past tests of them. No orders are placed from here."""

from __future__ import annotations

from typing import Any

from flask import Blueprint, jsonify, request, session
from flask.typing import ResponseReturnValue

from database import trade_setups_db as store
from limiter import limiter
from services.stock_filter.clock import iso, now_ist, stored
from services.stock_filter.scan import ScanError
from services.trade_setups import past_test
from services.trade_setups.settings import (
    STARTING_SETUPS,
    SetupError,
    complete,
    describe,
    parse_name,
    parse_setup,
)
from utils.logging import get_logger
from utils.session import check_session_validity

logger = get_logger(__name__)

trade_setups_bp = Blueprint("trade_setups_bp", __name__, url_prefix="/trade-setups")

_api_limit = limiter.shared_limit("120 per minute", scope="trade_setups_api")

_STOCK = "stock"


def _error(message: str, code: int) -> ResponseReturnValue:
    return jsonify({"status": "error", "message": message}), code


@trade_setups_bp.errorhandler(SetupError)
def _refused(error: SetupError) -> ResponseReturnValue:
    return _error(str(error), 400)


def _body() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise SetupError("The request could not be read. Reload the page and try again.")
    return payload


def _setups(user_id: str) -> list[dict[str, Any]]:
    """The trader's setups; the starting ones are saved the first time."""
    found = store.list_setups(user_id, _STOCK)
    if not found:
        for name, config in STARTING_SETUPS.items():
            store.save_setup(user_id, _STOCK, name, config, stored(now_ist()))
        found = store.list_setups(user_id, _STOCK)
    return [
        {**setup, "config": complete(setup["config"]), "updated_at": iso(setup["updated_at"])}
        for setup in found
    ]


@trade_setups_bp.route("/api/setups", methods=["GET"])
@check_session_validity
@_api_limit
def list_setups() -> ResponseReturnValue:
    """Every setup, and what each setting is and accepts."""
    return jsonify(
        {
            "status": "success",
            "data": {"setups": _setups(session["user"]), "settings": describe()},
        }
    )


def _save(setup_id: int | None) -> ResponseReturnValue:
    payload = _body()
    name, config = parse_name(payload.get("name")), parse_setup(payload.get("config"))
    user = session["user"]
    if setup_id is not None and store.get_setup(user, setup_id) is None:
        return _error("That setup is no longer saved. Reload the page.", 404)
    saved = store.save_setup(user, _STOCK, name, config, stored(now_ist()), setup_id)
    if saved is None:
        return _error(f"You already have a setup called {name}. Choose another name.", 409)
    return jsonify({"status": "success", "data": {"id": saved}})


@trade_setups_bp.route("/api/setups", methods=["POST"])
@check_session_validity
@_api_limit
def add_setup() -> ResponseReturnValue:
    """Save a new setup. Body: ``{"name": ..., "config": {...}}``."""
    return _save(None)


@trade_setups_bp.route("/api/setups/<int:setup_id>", methods=["PUT"])
@check_session_validity
@_api_limit
def change_setup(setup_id: int) -> ResponseReturnValue:
    """Change a setup's name and settings. Past results keep the settings they were tested with."""
    return _save(setup_id)


@trade_setups_bp.route("/api/setups/<int:setup_id>", methods=["DELETE"])
@check_session_validity
@_api_limit
def delete_setup(setup_id: int) -> ResponseReturnValue:
    if len(store.list_setups(session["user"], _STOCK)) <= 1:
        return _error("Keep at least one setup. Change this one instead.", 409)
    if not store.delete_setup(session["user"], setup_id):
        return _error("That setup is no longer saved. Reload the page.", 404)
    return jsonify({"status": "success"})


def _test_reply(test: dict[str, Any]) -> dict[str, Any]:
    return {
        **test,
        "started_at": iso(test["started_at"]),
        "finished_at": iso(test["finished_at"]),
    }


@trade_setups_bp.route("/api/tests", methods=["GET"])
@check_session_validity
@_api_limit
def list_tests() -> ResponseReturnValue:
    """The trader's past tests, newest first, without their trades."""
    return jsonify(
        {
            "status": "success",
            "data": {
                "tests": [_test_reply(test) for test in store.list_tests(session["user"])],
                "most_days": past_test.MOST_DAYS,
                "most_setups": past_test.MOST_SETUPS,
                "most_symbols": past_test.MOST_SYMBOLS,
            },
        }
    )


@trade_setups_bp.route("/api/tests", methods=["POST"])
@check_session_validity
@_api_limit
def start_test() -> ResponseReturnValue:
    """Test saved setups on past days.

    Body: ``{"setup_ids": [...], "days": 20, "symbols": [...], "worse_pct": 0.05}``. With no
    symbols, each day's stocks come from the saved Intraday Stocks filters.
    """
    payload, user = _body(), session["user"]
    ids = payload.get("setup_ids")
    if not isinstance(ids, list) or not all(type(item) is int for item in ids):
        raise SetupError("Choose the setups to test.")
    chosen = {}
    for setup_id in dict.fromkeys(ids):
        setup = store.get_setup(user, setup_id)
        if setup is None:
            return _error("A setup you chose is no longer saved. Reload the page.", 404)
        chosen[setup["name"]] = parse_setup(complete(setup["config"]))
    try:
        test_id = past_test.start(user, past_test.parse_request(payload, chosen))
    except ScanError as error:
        return _error(str(error), 409)
    if test_id is None:
        return _error("A test is already running. Wait for it, or stop it first.", 409)
    return jsonify({"status": "success", "data": {"id": test_id}}), 202


@trade_setups_bp.route("/api/tests/<int:test_id>", methods=["GET"])
@check_session_validity
@_api_limit
def get_test(test_id: int) -> ResponseReturnValue:
    """One test with its results."""
    test = store.get_test(session["user"], test_id)
    if test is None:
        return _error("That test is no longer saved.", 404)
    return jsonify({"status": "success", "data": _test_reply(test)})


@trade_setups_bp.route("/api/tests/<int:test_id>/stop", methods=["POST"])
@check_session_validity
@_api_limit
def stop_test(test_id: int) -> ResponseReturnValue:
    if not store.stop_test(session["user"], test_id, stored(now_ist())):
        return _error("That test is not running.", 409)
    return jsonify({"status": "success"})


@trade_setups_bp.route("/api/tests/<int:test_id>", methods=["DELETE"])
@check_session_validity
@_api_limit
def delete_test(test_id: int) -> ResponseReturnValue:
    if not store.delete_test(session["user"], test_id):
        return _error("That test is running or no longer saved.", 409)
    return jsonify({"status": "success"})
