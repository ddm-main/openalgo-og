"""The Today page's own routes: stock filters, NSE data, and the day's list. No orders.

The intraday and the swing list are filtered and stored apart, and leave here as one.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from flask import Blueprint, jsonify, request, session
from flask.typing import ResponseReturnValue

from database import stock_filter_db as store
from limiter import limiter
from services.stock_filter import (
    delivery,
    details,
    fundamentals,
    nse_daily,
    scan,
    schedule,
    swing,
    together,
    week,
)
from services.stock_filter.clock import iso, month_of, now_ist, stored
from services.stock_filter.filters import (
    KINDS,
    SHARED,
    FilterConfigError,
    default_config,
    parse_both,
    rules_for,
)
from services.trade_setups import past_list
from utils.logging import get_logger
from utils.session import check_session_validity
from utils.trading_calendar import is_trading_day, prev_trading_day

logger = get_logger(__name__)

stock_trading_bp = Blueprint("stock_trading_bp", __name__, url_prefix="/stock-trading")

_api_limit = limiter.shared_limit("120 per minute", scope="stock_trading_api")


def _error(message: str, code: int, field: str | None = None) -> ResponseReturnValue:
    """A refusal; ``field`` is the setting the page shows it beside, such as ``price.min``."""
    return jsonify({"status": "error", "message": message, "field": field}), code


def _body() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise FilterConfigError("The request could not be read. Reload the page and try again.")
    return payload


@stock_trading_bp.errorhandler(FilterConfigError)
def _wrong_request(error: FilterConfigError) -> ResponseReturnValue:
    return _error(str(error), 400, error.field)


def _list_reply(user: str, day: date) -> dict[str, Any] | None:
    found = together.lists(store.get_list(user, day), store.get_list(user, day, "swing"))
    if found is None:
        return None
    scanned_at, swing_at = found["scanned_at"], found["swing_at"]
    closes = store.closes_on(day, [stock["symbol"] for stock in found["stocks"]])
    moved = week.changes(day, {stock["symbol"]: stock["price"] for stock in found["stocks"]})
    return {
        **found,
        "trade_date": day.isoformat(),
        "scanned_at": iso(scanned_at),
        "checked_at": iso(found["checked_at"]),
        "swing_at": iso(swing_at),
        # Worked out from past prices, not made by a scan on the day.
        "made_later": any(at is not None and at.date() > day for at in (scanned_at, swing_at)),
        "stocks": [
            {
                **stock,
                "joined_at": iso(stock["joined_at"]),
                "removed_at": iso(stock["removed_at"]),
                "day_close": closes.get(stock["symbol"]),
                "week_pct": moved.get(stock["symbol"]),
            }
            for stock in found["stocks"]
        ],
    }


def _file_reply(found: tuple[int, datetime] | None) -> dict[str, Any] | None:
    return None if found is None else {"companies": found[0], "uploaded_at": iso(found[1])}


@stock_trading_bp.route("/api/state", methods=["GET"])
@check_session_validity
@_api_limit
def state() -> ResponseReturnValue:
    """Everything the page shows: settings, NSE's figures and what is running."""
    user = session["user"]
    now = now_ist()
    problem = None
    configs = {}
    for kind in KINDS:
        try:
            configs[kind], _enabled = scan.settings_for(user, kind)
        except FilterConfigError:
            logger.exception("Stored %s filters cannot be read", kind)
            configs[kind] = default_config(kind)
            problem = (
                "Your saved filters could not be read, so the starting set is shown. Save again."
            )
    loaded = store.loaded_dates()
    held = sorted((day for day, shares in loaded.items() if shares > 0), reverse=True)
    newest, needed = nse_daily.newest_expected(now), schedule.days_needed(user)
    return jsonify(
        {
            "status": "success",
            "data": {
                "configs": {kind: config.to_dict() for kind, config in configs.items()},
                "enabled": store.makes_daily_lists(user),
                "settings_problem": problem,
                "filters": {
                    kind: [
                        {
                            "id": key,
                            "label": rule.label,
                            "shared": key in SHARED,
                            "fields": {
                                name: {
                                    "min": field.minimum,
                                    "max": field.maximum,
                                    "whole": field.whole,
                                }
                                for name, field in rule.fields.items()
                            },
                        }
                        for key, rule in rules_for(kind).items()
                    ]
                    for kind in KINDS
                },
                "nse": {
                    "ready": not nse_daily.missing_dates(newest, loaded, needed),
                    "delivery_ready": not delivery.missing(delivery.newest_days(loaded)),
                    "latest": held[0].isoformat() if held else None,
                    "expected": newest.isoformat(),
                    "days": min(len(held), needed),
                    "days_needed": needed,
                    "problem": schedule.load_problem(),
                },
                "company_file": _file_reply(store.fundamentals_file()),
                "today": now.date().isoformat(),
                "trading_day": is_trading_day(now.date()),
                "last_trading_day": prev_trading_day(now.date()).isoformat(),
                "running": scan.running_job(),
            },
        }
    )


@stock_trading_bp.route("/api/days", methods=["GET"])
@check_session_validity
@_api_limit
def show_days() -> ResponseReturnValue:
    """The trading days of a month up to today (``?month=2026-12``), and how many stocks each lists."""
    try:
        first, last = month_of(request.args.get("month"))
    except ValueError:
        return _error("Choose the month again. It could not be read.", 400)
    last = min(last, now_ist().date())
    listed = store.listed_between(session["user"], first, last)
    days = [first + timedelta(days=count) for count in range((last - first).days + 1)]
    return jsonify(
        {
            "status": "success",
            "data": [
                {"date": day.isoformat(), "listed": listed.get(day)}
                for day in days
                if is_trading_day(day)
            ],
        }
    )


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise FilterConfigError("Choose the day again. It could not be read.") from None


@stock_trading_bp.route("/api/days/<day>", methods=["GET"])
@check_session_validity
@_api_limit
def show_day(day: str) -> ResponseReturnValue:
    """The list of one day, and whether it is being worked out."""
    user, chosen = session["user"], _day(day)
    making = past_list.progress_of(user)
    return jsonify(
        {
            "status": "success",
            "data": {
                "date": chosen.isoformat(),
                "trading_day": is_trading_day(chosen),
                "list": _list_reply(user, chosen),
                "making": None
                if making is None
                else {
                    "date": making.day.isoformat(),
                    "stage": making.stage,
                    "done": making.done,
                    "total": making.total,
                    "problem": making.problem,
                },
            },
        }
    )


@stock_trading_bp.route("/api/days/<day>/list", methods=["POST"])
@check_session_validity
@_api_limit
def make_past_list(day: str) -> ResponseReturnValue:
    """Work out which stocks the saved filters would have listed on a day that is over."""
    try:
        started = past_list.start(session["user"], _day(day))
    except scan.ScanError as error:
        return _error(str(error), 409)
    if not started:
        return _error("Another day's list is being made. Wait for it to finish.", 409)
    return jsonify({"status": "success"}), 202


@stock_trading_bp.route("/api/settings", methods=["PUT"])
@check_session_validity
@_api_limit
def save_settings() -> ResponseReturnValue:
    """Save the filters of both lists, and whether stocks are found every trading day.

    Body: ``{"enabled": true, "configs": {"stock": {...}, "swing": {...}}}``.
    """
    payload = _body()
    enabled = payload.get("enabled")
    if not isinstance(enabled, bool):
        raise FilterConfigError("Find stocks every trading day must be on or off.")
    configs = {
        kind: config.to_dict() for kind, config in parse_both(payload.get("configs")).items()
    }
    store.save_both_settings(session["user"], configs, enabled, stored(now_ist()))
    return jsonify({"status": "success"})


@stock_trading_bp.route("/api/try", methods=["POST"])
@check_session_validity
@_api_limit
def try_filters() -> ResponseReturnValue:
    """Run the filters on the page, saved or not, over NSE's last loaded day."""
    configs, now = parse_both(_body().get("configs")), now_ist()
    try:
        day = scan.try_on_last_day(configs["stock"], now)
        rising = swing.try_on_last_day(configs["swing"], now)
    except (nse_daily.NseDataError, scan.ScanError) as error:
        return _error(str(error), 409)
    found = [[{**row, "removed": False} for row in each["stocks"]] for each in (day, rising)]
    return jsonify({"status": "success", "data": {**day, "stocks": together.rows(*found)}})


def _start(job: schedule.Job) -> ResponseReturnValue:
    if not schedule.start_now(job, session["user"]):
        return _error("OpenAlgo is already loading or scanning. Wait for it to finish.", 409)
    return jsonify({"status": "success"}), 202


@stock_trading_bp.route("/api/load", methods=["POST"])
@check_session_validity
@_api_limit
def load_nse() -> ResponseReturnValue:
    """Download the NSE days a scan still needs."""
    return _start("load")


@stock_trading_bp.route("/api/scan", methods=["POST"])
@check_session_validity
@_api_limit
def scan_now() -> ResponseReturnValue:
    """Make today's list again from the saved filters. Before the market opens, its swing stocks."""
    now = now_ist()
    opened = now.hour * 60 + now.minute >= scan.FIRST_SCAN_MINUTE
    return _start("lists" if opened else "swing")


@stock_trading_bp.route("/api/stocks/<symbol>", methods=["PATCH"])
@check_session_validity
@_api_limit
def change_stock(symbol: str) -> ResponseReturnValue:
    """Take a stock off today's list, or put it back. Body: ``{"removed": true|false}``."""
    removed = _body().get("removed")
    if not isinstance(removed, bool):
        raise FilterConfigError("The request could not be read. Reload the page and try again.")
    if not store.set_removed(session["user"], now_ist().date(), symbol, removed):
        return _error("That stock is not on your list.", 404)
    return jsonify({"status": "success"})


@stock_trading_bp.route("/api/stocks/<symbol>", methods=["GET"])
@check_session_validity
@_api_limit
def stock_details(symbol: str) -> ResponseReturnValue:
    """What is known about one stock: NSE's figures, its daily chart and the uploaded figures."""
    try:
        found = details.of(session["user"], symbol.strip().upper(), now_ist())
    except scan.ScanError as error:
        return _error(str(error), 404)
    return jsonify({"status": "success", "data": found})


@stock_trading_bp.route("/api/company-figures", methods=["PUT"])
@check_session_validity
@_api_limit
def upload_company_figures() -> ResponseReturnValue:
    """Replace the company figures. Body: ``{"text": "<the CSV file's text>"}``."""
    try:
        found = fundamentals.parse_file(_body().get("text"))
    except fundamentals.FileRefused as error:
        return _error(str(error), 400)
    store.save_fundamentals(found, stored(now_ist()))
    with_pe = sum(1 for values in found.values() if fundamentals.pe_of(values) is not None)
    return jsonify({"status": "success", "data": {"companies": len(found), "with_pe": with_pe}})
