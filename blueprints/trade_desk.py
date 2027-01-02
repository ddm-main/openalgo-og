"""Running trade setups: what is on, its trades, and what the trader asks of them.

Nothing here sends an order. A request is written down, and the desk's own job
(``services.trade_desk.desk``) acts on it within a few seconds.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import asdict
from datetime import date, datetime, timedelta
from typing import Any

from flask import Blueprint, jsonify, request, session
from flask.typing import ResponseReturnValue

from database import trade_desk_db as store
from database import trade_setups_db
from limiter import limiter
from services.risk import Side
from services.stock_filter.clock import iso, month_of, now_ist, stored
from services.stock_filter.scan import ScanError
from services.strategy_module.order_dispatch import resolve_session
from services.trade_desk import (
    absences,
    ai_check,
    ai_results,
    book,
    by_hand,
    checks,
    desk,
    fresh,
    history,
    readiness,
    schedule,
    settings,
    signals,
    studies,
    watching,
)
from services.trade_desk.closing import levels_make_sense
from services.trade_desk.context import judged, open_gain
from services.trade_desk.history import money, trade_reply
from services.trade_setups.past_candles import CandlesUnavailable
from services.trade_setups.saved import setups_of
from services.trade_setups.settings import FORMS, SetupError, complete, parse_setup
from utils.logging import get_logger
from utils.session import check_session_validity

logger = get_logger(__name__)

trade_desk_bp = Blueprint("trade_desk_bp", __name__, url_prefix="/trade-desk")

_api_limit = limiter.shared_limit("240 per minute", scope="trade_desk_api")

_RELOAD = "The request could not be read. Reload the page and try again."
_LONGEST_SYMBOL = 30
_NO_TRADE = "That trade is no longer open. Reload the page."


def _error(message: str, code: int) -> ResponseReturnValue:
    return jsonify({"status": "error", "message": message}), code


@trade_desk_bp.errorhandler(SetupError)
def _refused(error: SetupError) -> ResponseReturnValue:
    return _error(str(error), 400)


@trade_desk_bp.errorhandler(ScanError)
@trade_desk_bp.errorhandler(CandlesUnavailable)
def _not_ready(error: ScanError | CandlesUnavailable) -> ResponseReturnValue:
    return _error(str(error), 409)


def _body(*names: str) -> dict[str, Any]:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or set(payload) != set(names):
        raise SetupError(_RELOAD)
    return payload


def _run_reply(run: Mapping[str, Any], rows: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
    today = run["day"] == now.date()
    state = book.state_from_dict(run["state"]) if today else None
    blocked = run["note"].startswith(signals.NOT_TRADING)
    open_now = sum(
        row["gross"] - row["charges"] + open_gain(row) for row in rows if row["run_id"] == run["id"]
    )
    return {
        "id": run["id"],
        "kind": run["kind"],
        "setup_id": run["setup_id"],
        "name": run["name"],
        "mode": run["mode"],
        "status": run["status"],
        # What was said of the candles is about a market that is open. What blocks a run still does.
        "note": run["note"] if blocked or (today and now.time() < absences.CLOSES) else "",
        "blocked": blocked,
        "started_at": iso(run["started_at"]),
        "money": money(open_now + (0 if state is None else state.realized)),
        "trades": 0 if state is None else state.trades,
        "stops": 0 if state is None else state.stops,
        "ended": None if state is None or state.ended is None else state.ended.value,
    }


def _kinds() -> list[str]:
    """The kinds of setup a page asks for: ``?kinds=stock,swing`` or ``?kinds=option``."""
    kinds = request.args.get("kinds", "").split(",")
    if not set(kinds) <= set(FORMS):
        raise SetupError(_RELOAD)
    return kinds


@trade_desk_bp.route("/api/days", methods=["GET"])
@check_session_validity
@_api_limit
def show_days() -> ResponseReturnValue:
    """What each day of a month made (``?kinds=stock&month=2026-12``), Sandbox and Live apart."""
    kinds = _kinds()
    try:
        first, last = month_of(request.args.get("month"))
    except ValueError:
        raise SetupError(_RELOAD) from None
    days = history.days_between(session["user"], kinds, first, last)
    return jsonify({"status": "success", "data": days})


@trade_desk_bp.route("/api/days/<day>", methods=["GET"])
@check_session_validity
@_api_limit
def show_day(day: str) -> ResponseReturnValue:
    """Every trade that opened or closed on a day (``?kinds=stock,swing``)."""
    kinds = _kinds()
    try:
        chosen = date.fromisoformat(day)
    except ValueError:
        raise SetupError("Choose the day again. It could not be read.") from None
    return jsonify({"status": "success", "data": history.trades_on(session["user"], kinds, chosen)})


@trade_desk_bp.route("/api/charts/<int:setup_id>", methods=["GET"])
@check_session_validity
@_api_limit
def show_chart(setup_id: int) -> ResponseReturnValue:
    """A stock's chart as a setup sees it (``?symbol=SBIN&day=2026-12-28``), today without a day."""
    symbol = request.args.get("symbol", "").strip().upper()
    if not 1 <= len(symbol) <= _LONGEST_SYMBOL:
        raise SetupError("Choose a stock.")
    now = now_ist()
    asked = request.args.get("day")
    day = now.date() if asked is None else _day(asked)
    found = watching.view(session["user"], setup_id, symbol, day, now)
    return jsonify({"status": "success", "data": found})


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise SetupError("Choose the day again. It could not be read.") from None


@trade_desk_bp.route("/api/studies/<int:setup_id>", methods=["GET"])
@check_session_validity
@_api_limit
def show_study(setup_id: int) -> ResponseReturnValue:
    """What a strategy's own trades show: ``?mode=sandbox`` with ``&day=2026-12-28``, or every day."""
    mode, asked, now = request.args.get("mode"), request.args.get("day"), now_ist()
    if mode not in ("sandbox", "live"):
        raise SetupError(_RELOAD)
    day = None if asked is None else _day(asked)
    if day is not None and day > now.date():
        raise SetupError("Choose a day up to today.")
    found = studies.study(session["user"], setup_id, mode, day, now)
    return jsonify({"status": "success", "data": found})


@trade_desk_bp.route("/api/opinions/<int:setup_id>", methods=["GET"])
@check_session_validity
@_api_limit
def show_opinions(setup_id: int) -> ResponseReturnValue:
    """What the AI check did for a strategy: ``?mode=sandbox`` or ``?mode=live``."""
    mode, user = request.args.get("mode"), session["user"]
    if mode not in ("sandbox", "live"):
        raise SetupError(_RELOAD)
    if trade_setups_db.get_setup(user, setup_id) is None:
        raise SetupError("That strategy is no longer saved. Reload the page.")
    found = ai_results.results(user, setup_id, mode, stored(now_ist()))
    return jsonify({"status": "success", "data": found})


@trade_desk_bp.route("/api/desk", methods=["GET"])
@check_session_validity
@_api_limit
def show_desk() -> ResponseReturnValue:
    """Everything the page shows for a section: ``?kinds=stock,swing`` or ``?kinds=option``."""
    kinds = _kinds()
    user, now = session["user"], stored(now_ist())
    midnight = datetime.combine(now.date(), datetime.min.time())
    active = store.active_trades(user)
    runs = [run for run in store.list_runs(user) if run["kind"] in kinds]
    ids = {run["id"] for run in runs}
    closed = store.closed_between(user, midnight, midnight + timedelta(days=1))
    ended = {run["id"]: store.get_run(run["id"]) for run in runs}
    for row in closed:
        if row["run_id"] not in ended:
            ended[row["run_id"]] = store.get_run(row["run_id"])
    ids |= {run_id for run_id, run in ended.items() if run is not None and run["kind"] in kinds}
    names = {
        run_id: (run["setup_id"], run["name"]) for run_id, run in ended.items() if run is not None
    }
    setups = [
        {"id": setup["id"], "name": setup["name"], "kind": kind, "hidden": setup["hidden"]}
        for kind in kinds
        for setup in setups_of(user, kind, now)
    ]
    return jsonify(
        {
            "status": "success",
            "data": {
                "over": now.time() >= absences.CLOSES,
                "priced_at": iso(desk.priced_at.get(user)),
                "setups": setups,
                "runs": [_run_reply(run, active, now) for run in runs],
                "open": [
                    trade_reply(row, *names[row["run_id"]])
                    for row in active
                    if row["run_id"] in ids
                ],
                "closed": [
                    trade_reply(row, *names[row["run_id"]])
                    for row in reversed(closed)
                    if row["run_id"] in ids
                ],
                "ordered": by_hand.waiting(user, now),
                "events": [
                    {
                        "id": event["id"],
                        "at": iso(event["at"]),
                        "tone": event["tone"],
                        "text": event["text"],
                    }
                    for event in store.list_events(user)
                    if event["at"] >= midnight
                    and (event["run_id"] is None or event["run_id"] in ids)
                ],
                "settings": settings.load(user),
                "overrides": [
                    {"symbol": symbol, **values}
                    for symbol, values in sorted(store.get_overrides(user, now.date()).items())
                ],
            },
        }
    )


@trade_desk_bp.route("/api/ready", methods=["GET"])
@check_session_validity
@_api_limit
def show_ready() -> ResponseReturnValue:
    """Whether a section is ready to trade today: ``?kinds=stock,swing`` or ``?kinds=option``."""
    closed, parts = readiness.look(session["user"], _kinds(), now_ist())
    data = {"closed": closed, "parts": [asdict(part) for part in parts]}
    return jsonify({"status": "success", "data": data})


def _asked(setup_id: Any, mode: Any) -> tuple[dict[str, Any], checks.Asked]:
    if type(setup_id) is not int or mode not in ("sandbox", "live"):
        raise SetupError(_RELOAD)
    user = session["user"]
    setup = trade_setups_db.get_setup(user, setup_id)
    if setup is None:
        raise SetupError("That strategy is no longer saved. Reload the page.")
    setup["config"] = parse_setup(complete(setup["config"], setup["kind"]), setup["kind"])
    return setup, checks.asked_now(user, setup, mode, now_ist())


@trade_desk_bp.route("/api/checks", methods=["POST"])
@check_session_validity
@_api_limit
def ready_check() -> ResponseReturnValue:
    """Whether a setup may start. Body: ``{"setup_id": 1, "mode": "sandbox"}``."""
    payload = _body("setup_id", "mode")
    _setup, asked = _asked(payload["setup_id"], payload["mode"])
    found = checks.run_checks(asked)
    ready = all(check.ok for check in found if check.needed)
    return jsonify(
        {"status": "success", "data": {"ready": ready, "checks": [asdict(each) for each in found]}}
    )


@trade_desk_bp.route("/api/runs", methods=["POST"])
@check_session_validity
@_api_limit
def start_run() -> ResponseReturnValue:
    """Switch a setup on. Body: ``{"setup_id": 1, "mode": "sandbox"}``."""
    payload = _body("setup_id", "mode")
    setup, asked = _asked(payload["setup_id"], payload["mode"])
    failed = [each for each in checks.run_checks(asked) if each.needed and not each.ok]
    if failed:
        return _error(f"{failed[0].label}: {failed[0].words}", 409)
    broker, account = "", None
    if asked.mode == "live":
        _token, found, account, error = resolve_session(asked.api_key)
        if error or not found:
            return _error("Log in to your broker first.", 409)
        broker = found
    user, now = session["user"], stored(now_ist())
    # Stopping and starting again on one day does not begin the day's counts afresh.
    before = store.earlier_today(user, setup["id"], asked.mode, now.date()) or {}
    run_id = store.start_run(
        {
            "user_id": user,
            "kind": setup["kind"],
            "setup_id": setup["id"],
            "name": setup["name"],
            "mode": asked.mode,
            "broker": broker,
            "account": account,
            "state": {},
            "started_at": now,
            **before,
        }
    )
    if run_id is None:
        return _error("This strategy is already running.", 409)
    store.add_event(
        user, run_id, "info", f"{setup['name']} started in {asked.mode.capitalize()}.", now
    )
    return jsonify({"status": "success", "data": {"id": run_id}})


@trade_desk_bp.route("/api/runs/<int:run_id>/stop", methods=["POST"])
@check_session_validity
@_api_limit
def stop_run(run_id: int) -> ResponseReturnValue:
    """Close a setup's trades and switch it off."""
    if not store.ask_stop(session["user"], run_id):
        return _error("That strategy is not running.", 409)
    return jsonify({"status": "success"})


@trade_desk_bp.route("/api/trades/<int:trade_id>/close", methods=["POST"])
@check_session_validity
@_api_limit
def close_trade(trade_id: int) -> ResponseReturnValue:
    if not store.ask_change(session["user"], trade_id, close_asked=True):
        return _error(_NO_TRADE, 409)
    return jsonify({"status": "success"})


def _price(value: Any, name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SetupError(f"The {name} must be a price.")
    if not math.isfinite(value) or value <= 0:
        raise SetupError(f"The {name} must be a price above zero.")
    return float(value)


@trade_desk_bp.route("/api/trades/<int:trade_id>/levels", methods=["POST"])
@check_session_validity
@_api_limit
def change_levels(trade_id: int) -> ResponseReturnValue:
    """Move an open trade's stop loss or target. Body: ``{"stop": 98.5, "target": null}``."""
    payload = _body("stop", "target")
    stop, target = _price(payload["stop"], "stop loss"), _price(payload["target"], "target")
    row = store.get_trade(session["user"], trade_id)
    if row is None or row["status"] != "open":
        return _error(_NO_TRADE, 409)
    if stop is None and target is None:
        raise SetupError("Enter a new stop loss or target.")
    side = Side(row["state"]["risk"]["side"])
    price = row["last_price"]
    if judged(row) == (row["symbol"], row["exchange"]) and (
        price is None or not levels_make_sense(side, price, stop, target)
    ):
        raise SetupError(
            "The stop loss must be on the losing side of the price and the target on the winning "
            "side."
        )
    if not store.ask_change(
        session["user"], trade_id, change_asked={"stop": stop, "target": target}
    ):
        return _error(_NO_TRADE, 409)
    return jsonify({"status": "success"})


@trade_desk_bp.route("/api/trades/<int:trade_id>/answer", methods=["POST"])
@check_session_validity
@_api_limit
def answer_trade(trade_id: int) -> ResponseReturnValue:
    """Say whether a position OpenAlgo could not read is still held. Body: ``{"held": true}``."""
    payload = _body("held")
    if not isinstance(payload["held"], bool):
        raise SetupError(_RELOAD)
    row = store.get_trade(session["user"], trade_id)
    if row is None or row["status"] != "check":
        return _error(_NO_TRADE, 409)
    store.ask_change(session["user"], trade_id, change_asked={"held": payload["held"]})
    return jsonify({"status": "success"})


@trade_desk_bp.route("/api/settings", methods=["PUT"])
@check_session_validity
@_api_limit
def save_settings() -> ResponseReturnValue:
    """Save what holds for every setup together."""
    config = settings.parse(request.get_json(silent=True))
    saved = settings.load(session["user"])
    needed = settings.opinions_needed(config)
    # Another setting can still be saved after a model was removed.
    asks_more = not saved["ai_check"] or needed > settings.opinions_needed(saved)
    if config["ai_check"] and asks_more and not ai_check.can_ask(needed):
        models = "two AI models with their keys" if needed > 1 else "an AI model with its key"
        raise SetupError(f"Add {models} under Agent, Models first. Then switch the check on.")
    settings.save(session["user"], config, now_ist().date())
    return jsonify({"status": "success"})


@trade_desk_bp.route("/api/fresh", methods=["GET"])
@check_session_validity
@_api_limit
def show_fresh() -> ResponseReturnValue:
    """What starting fresh would clear, and the rounds that ended before."""
    return jsonify({"status": "success", "data": fresh.shown(session["user"])})


@trade_desk_bp.route("/api/fresh", methods=["POST"])
@check_session_validity
@_api_limit
def start_fresh() -> ResponseReturnValue:
    """Clear the Sandbox. Body: ``{"stock_money": 100000, "option_money": 100000}``."""
    fresh.start(session["user"], _body("stock_money", "option_money"), now_ist())
    return jsonify({"status": "success"})


_OWN = {"stop_pct": "stop loss", "target_pct": "target"}
_VALUES = (*_OWN, "quantity")


@trade_desk_bp.route("/api/overrides", methods=["PUT"])
@check_session_validity
@_api_limit
def save_override() -> ResponseReturnValue:
    """A stock's own stop loss, target and quantity for today's new trades; all null removes them."""
    payload = _body("symbol", *_VALUES)
    symbol, values = _own_values(payload)
    kept = values if any(value is not None for value in values.values()) else None
    store.save_override(session["user"], now_ist().date(), symbol, kept)
    return jsonify({"status": "success"})


def _own_values(payload: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """A stock with the stop loss, target and quantity chosen for it, null where none is."""
    symbol = payload["symbol"]
    if not isinstance(symbol, str) or not 1 <= len(symbol.strip()) <= _LONGEST_SYMBOL:
        raise SetupError("Enter a stock name such as SBIN.")
    values: dict[str, Any] = {name: _price(payload[name], label) for name, label in _OWN.items()}
    if any(value is not None and value > 50 for value in values.values()):  # noqa: PLR2004 - percent
        raise SetupError("A stop loss or target can be at most 50% away.")
    quantity = payload["quantity"]
    if quantity is not None and (type(quantity) is not int or not 1 <= quantity <= 1_000_000):
        raise SetupError("The quantity must be a whole number of shares.")
    values["quantity"] = quantity
    return symbol.strip().upper(), values


def _order_asked() -> by_hand.Order:
    payload = _body("run_id", "symbol", "side", *_VALUES)
    if type(payload["run_id"]) is not int or payload["side"] not in ("buy", "sell"):
        raise SetupError(_RELOAD)
    symbol, values = _own_values(payload)
    side = Side.BUY if payload["side"] == "buy" else Side.SELL
    return by_hand.Order(payload["run_id"], symbol, side, **values)


@trade_desk_bp.route("/api/orders/plan", methods=["POST"])
@check_session_validity
@_api_limit
def plan_order() -> ResponseReturnValue:
    """What an order placed by hand would be, or why it would be refused. Sends nothing."""
    return jsonify(
        {"status": "success", "data": by_hand.plan(session["user"], _order_asked(), now_ist())}
    )


@trade_desk_bp.route("/api/orders/opinion", methods=["POST"])
@check_session_validity
@_api_limit
def order_opinion() -> ResponseReturnValue:
    """What the AI check says about an order, asked again until it answers. Sends no order."""
    found = by_hand.opinion(session["user"], _order_asked(), now_ist())
    return jsonify({"status": "success", "data": found})


@trade_desk_bp.route("/api/orders", methods=["POST"])
@check_session_validity
@_api_limit
def place_order() -> ResponseReturnValue:
    """Hand an order the trader confirmed to the desk, with the numbers the page showed."""
    order = _order_asked()
    if order.quantity is None or order.stop_pct is None:
        raise SetupError("The quantity and the stop loss are missing. Open the order again.")
    by_hand.ask(session["user"], order, now_ist())
    return jsonify({"status": "success"}), 202


@trade_desk_bp.route("/api/review", methods=["GET"])
@check_session_validity
@_api_limit
def show_review() -> ResponseReturnValue:
    """The last morning review."""
    found = store.get_review(session["user"])
    data = None if found is None else {"at": iso(found["at"]), **found["result"]}
    return jsonify({"status": "success", "data": data})


@trade_desk_bp.route("/api/review", methods=["POST"])
@check_session_validity
@_api_limit
def start_review() -> ResponseReturnValue:
    """Look at every position again now."""
    schedule.review_now(session["user"])
    return jsonify({"status": "success"}), 202
