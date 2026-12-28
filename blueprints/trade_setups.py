"""Saved trade setups and past tests of them. No orders are placed from here."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from flask import Blueprint, jsonify, request, session
from flask.typing import ResponseReturnValue

from database import trade_desk_db
from database import trade_setups_db as store
from limiter import limiter
from services.stock_filter.clock import iso, now_ist, stored
from services.stock_filter.scan import ScanError
from services.trade_setups import (
    cost,
    index_moves,
    option_days,
    outcomes,
    past_candles,
    past_test,
    results,
    versions,
)
from services.trade_setups import request as asked
from services.trade_setups.saved import setups_of
from services.trade_setups.settings import (
    FORMS,
    SetupError,
    complete,
    describe,
    parse_name,
    parse_setup,
)
from utils.logging import get_logger
from utils.session import check_session_validity
from utils.trading_calendar import is_trading_day, prev_trading_day

logger = get_logger(__name__)

trade_setups_bp = Blueprint("trade_setups_bp", __name__, url_prefix="/trade-setups")

_api_limit = limiter.shared_limit("120 per minute", scope="trade_setups_api")

#: Calendar days shown before a swing replay begins.
_CHART_DAYS_BEFORE = 60
_KIND_ERROR = "Choose stocks, swing or options. Reload the page."


def _error(message: str, code: int, field: str | None = None) -> ResponseReturnValue:
    """A refusal; ``field`` is the setting the page shows it beside, such as ``exits.stop.value``."""
    return jsonify({"status": "error", "message": message, "field": field}), code


@trade_setups_bp.errorhandler(SetupError)
def _refused(error: SetupError) -> ResponseReturnValue:
    return _error(str(error), 400, error.field)


def _body() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise SetupError("The request could not be read. Reload the page and try again.")
    return payload


def _kind(value: Any) -> str:
    if not isinstance(value, str) or value not in FORMS:
        raise SetupError(_KIND_ERROR)
    return value


def _setups(user_id: str, kind: str) -> list[dict[str, Any]]:
    """The trader's setups of one kind; the starting ones are saved the first time."""
    return [
        {
            **setup,
            "config": complete(setup["config"], kind),
            "updated_at": iso(setup["updated_at"]),
        }
        for setup in setups_of(user_id, kind, stored(now_ist()))
    ]


@trade_setups_bp.route("/api/setups", methods=["GET"])
@check_session_validity
@_api_limit
def list_setups() -> ResponseReturnValue:
    """Every setup of one kind (``?kind=stock``), and what each setting is and accepts."""
    kind = _kind(request.args.get("kind", "stock"))
    return jsonify(
        {
            "status": "success",
            "data": {"setups": _setups(session["user"], kind), "settings": describe(kind)},
        }
    )


@trade_setups_bp.route("/api/records", methods=["GET"])
@check_session_validity
@_api_limit
def show_records() -> ResponseReturnValue:
    """What each setup of a kind has made: today, in Sandbox and Live, and in its newest past test."""
    user, kind = session["user"], _kind(request.args.get("kind", "stock"))
    found = outcomes.records(user, kind, now_ist().date())
    for run in trade_desk_db.list_runs(user):
        if run["setup_id"] in found:
            found[run["setup_id"]].setdefault("running", []).append(run["mode"])
    return jsonify({"status": "success", "data": {str(key): row for key, row in found.items()}})


def _save(setup_id: int | None) -> ResponseReturnValue:
    payload = _body()
    user = session["user"]
    if setup_id is None:
        kind = _kind(payload.get("kind", "stock"))
    else:
        existing = store.get_setup(user, setup_id)
        if existing is None:
            return _error("That strategy is no longer saved. Reload the page.", 404)
        kind = existing["kind"]
    name, config = parse_name(payload.get("name")), parse_setup(payload.get("config"), kind)
    saved = store.save_setup(user, kind, name, config, stored(now_ist()), setup_id)
    if saved is None:
        return _error(
            f"You already have a strategy called {name}. Choose another name.", 409, "name"
        )
    return jsonify({"status": "success", "data": {"id": saved}})


@trade_setups_bp.route("/api/setups", methods=["POST"])
@check_session_validity
@_api_limit
def add_setup() -> ResponseReturnValue:
    """Save a new setup. Body: ``{"kind": "stock", "name": ..., "config": {...}}``."""
    return _save(None)


@trade_setups_bp.route("/api/setups/<int:setup_id>", methods=["PUT"])
@check_session_validity
@_api_limit
def change_setup(setup_id: int) -> ResponseReturnValue:
    """Change a setup's name and settings. Past results keep the settings they were tested with."""
    return _save(setup_id)


@trade_setups_bp.route("/api/setups/<int:setup_id>", methods=["PATCH"])
@check_session_validity
@_api_limit
def hide_setup(setup_id: int) -> ResponseReturnValue:
    """Hide a setup from the lists, or show it again. Body: ``{"hidden": true}``."""
    user, hidden = session["user"], _body().get("hidden")
    if not isinstance(hidden, bool):
        raise SetupError("The request could not be read. Reload the page and try again.")
    if hidden and any(run["setup_id"] == setup_id for run in trade_desk_db.list_runs(user)):
        return _error("This strategy is running. Stop it first, then hide it.", 409)
    if not store.set_hidden(user, setup_id, hidden=hidden):
        return _error("That strategy is no longer saved. Reload the page.", 404)
    return jsonify({"status": "success"})


@trade_setups_bp.route("/api/setups/<int:setup_id>", methods=["DELETE"])
@check_session_validity
@_api_limit
def delete_setup(setup_id: int) -> ResponseReturnValue:
    user = session["user"]
    setup = store.get_setup(user, setup_id)
    if setup is None:
        return _error("That strategy is no longer saved. Reload the page.", 404)
    if len(store.list_setups(user, setup["kind"])) <= 1:
        return _error("Keep at least one strategy. Change this one instead.", 409)
    if any(run["setup_id"] == setup_id for run in trade_desk_db.list_runs(user)):
        return _error("This strategy is running. Stop it first, then delete it.", 409)
    store.delete_setup(user, setup_id)
    return jsonify({"status": "success"})


@trade_setups_bp.route("/api/setups/<int:setup_id>/versions", methods=["GET"])
@check_session_validity
@_api_limit
def show_versions(setup_id: int) -> ResponseReturnValue:
    """A setup's settings each time they were changed, the newest first, and what each made."""
    user = session["user"]
    setup = store.get_setup(user, setup_id)
    if setup is None:
        return _error("That strategy is no longer saved. Reload the page.", 404)
    rows = [{**row, "saved_at": iso(row["saved_at"])} for row in versions.history(user, setup)]
    return jsonify({"status": "success", "data": rows})


@trade_setups_bp.route("/api/costs", methods=["POST"])
@check_session_validity
@_api_limit
def setup_costs() -> ResponseReturnValue:
    """What one example trade costs. Body: ``{"kind", "config", "price", "lot"}``; saves nothing."""
    payload = _body()
    kind = _kind(payload.get("kind", "stock"))
    config, price, lot = cost.parse_cost(payload, kind)
    found = cost.estimate(kind, config, price, lot, cost.charges(kind))
    return jsonify({"status": "success", "data": found})


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise SetupError("Choose the day again. It could not be read.") from None


@trade_setups_bp.route("/api/today", methods=["GET"])
@check_session_validity
@_api_limit
def show_today() -> ResponseReturnValue:
    """Today's date on the exchange's calendar, and the trading day before it."""
    today = now_ist().date()
    return jsonify(
        {
            "status": "success",
            "data": {
                "today": today.isoformat(),
                "trading_day": is_trading_day(today),
                "last_trading_day": prev_trading_day(today).isoformat(),
            },
        }
    )


@trade_setups_bp.route("/api/indexes/<day>", methods=["GET"])
@check_session_validity
@_api_limit
def show_indexes(day: str) -> ResponseReturnValue:
    """How each index the trader's option setups follow moved on a day."""
    chosen, now = _day(day), now_ist()
    if chosen > now.date():
        raise SetupError("Choose today or a day before it.")
    rows, problem = index_moves.moves(session["user"], chosen, now)
    return jsonify({"status": "success", "data": {"indexes": rows, "problem": problem}})


@trade_setups_bp.route("/api/days/<day>", methods=["GET"])
@check_session_validity
@_api_limit
def show_day(day: str) -> ResponseReturnValue:
    """What past tests traded on a day (``?kind=stock``), from the newest test of each setup."""
    kind = _kind(request.args.get("kind", "stock"))
    chosen = _day(day)
    return jsonify({"status": "success", "data": outcomes.on_day(session["user"], kind, chosen)})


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
    """The trader's past tests, newest first, with their results in short."""
    user = session["user"]
    return jsonify(
        {
            "status": "success",
            "data": {
                "tests": [
                    {**_test_reply(test), "summary": outcomes.summary(user, test)}
                    for test in store.list_tests(user)
                ],
                "most_days": asked.MOST_DAYS,
                "most_swing_days": asked.MOST_SWING_DAYS,
                "most_setups": asked.MOST_SETUPS,
                "most_symbols": asked.MOST_SYMBOLS,
                "fewest_compared_days": asked.FEWEST_COMPARED_DAYS,
                "most_replay_days": asked.MOST_REPLAY_DAYS,
                "most_replay_swing_days": asked.MOST_REPLAY_SWING_DAYS,
            },
        }
    )


@trade_setups_bp.route("/api/tests", methods=["POST"])
@check_session_validity
@_api_limit
def start_test() -> ResponseReturnValue:
    """Test saved setups on past days.

    Body: ``{"setup_ids": [...], "days": 20, "symbols": [...], "worse_pct": 0.05}``, and
    optionally ``"last_day": "2026-12-24"``, and ``"replay": true`` to play the days back or
    ``"compare": true`` to try one setup with every entry rule, or ``"improve": true`` to try the
    changes one setup's own trades speak for. With no symbols, each day's
    stocks come from the saved intraday filters.
    """
    payload, user = _body(), session["user"]
    ids = payload.get("setup_ids")
    if not isinstance(ids, list) or not all(type(item) is int for item in ids):
        raise SetupError("Choose the strategies to test.")
    chosen, kinds = {}, set()
    for setup_id in dict.fromkeys(ids):
        setup = store.get_setup(user, setup_id)
        if setup is None:
            return _error("A strategy you chose is no longer saved. Reload the page.", 404)
        kinds.add(setup["kind"])
        chosen[setup["name"]] = parse_setup(complete(setup["config"], setup["kind"]), setup["kind"])
    if len(kinds) > 1:
        raise SetupError("Test intraday, swing and option strategies separately.")
    try:
        test_id = past_test.start(user, asked.parse_request(payload, chosen, *kinds))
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
    result = test["result"] and results.by_hour(test["result"])
    return jsonify({"status": "success", "data": {**_test_reply(test), "result": result}})


@trade_setups_bp.route("/api/tests/<int:test_id>/play", methods=["POST"])
@check_session_validity
@_api_limit
def play_day(test_id: int) -> ResponseReturnValue:
    """Play one day of a finished test back: ``{"day": "2026-12-24"}``.

    Answers with the id of the replay, one already made of the same day when there is one.
    """
    day, user = _body().get("day"), session["user"]
    if not isinstance(day, str):
        raise SetupError("Choose the day again. It could not be read.")
    test = store.get_test(user, test_id)
    if test is None:
        return _error("That test is no longer saved.", 404)
    traded = (test["result"] or {}).get("setups") or []
    if test["status"] != "done" or not traded:
        raise SetupError("This test has no days to play.")
    wanted = asked.replay_of(test["request"], [row["date"] for row in traded[0]["days"]], day)
    same = wanted.to_dict()
    for each in store.list_tests(user):
        if each["request"] == same and each["status"] in ("done", "running"):
            return jsonify({"status": "success", "data": {"id": each["id"]}})
    try:
        replay_id = past_test.start(user, wanted)
    except ScanError as error:
        return _error(str(error), 409)
    if replay_id is None:
        return _error("A test is already running. Wait for it, or stop it first.", 409)
    return jsonify({"status": "success", "data": {"id": replay_id}}), 202


@trade_setups_bp.route("/api/tests/<int:test_id>/prices", methods=["GET"])
@check_session_validity
@_api_limit
def get_prices(test_id: int) -> ResponseReturnValue:
    """A stock's 1-minute candles on a day of a test (``?symbol=SBIN&day=2026-12-24``).

    For a swing test, its daily candles up to that day, with some from before the test.
    """
    test = store.get_test(session["user"], test_id)
    if test is None:
        return _error("That test is no longer saved.", 404)
    try:
        day = date.fromisoformat(request.args.get("day", ""))
    except ValueError:
        return _error("Choose the day again. It could not be read.", 400)
    symbol = request.args.get("symbol", "")
    if test["request"].get("kind") == "swing":
        back = timedelta(days=_CHART_DAYS_BEFORE + 2 * test["request"]["days"])
        candles = past_candles.saved_days(symbol, day - back, day)
    elif test["request"].get("kind") == "option":
        exchange = "NSE_INDEX" if symbol in option_days.INDEXES else "NFO"
        candles = past_candles.saved_day(symbol, day, exchange)
    else:
        candles = past_candles.saved_day(symbol, day)
    if candles is None or not len(candles):
        return _error("The prices of that day are no longer saved. Run the replay again.", 404)
    names = ("time", "open", "high", "low", "close", "volume")
    columns = {name: getattr(candles, name).tolist() for name in names}
    return jsonify({"status": "success", "data": columns})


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
