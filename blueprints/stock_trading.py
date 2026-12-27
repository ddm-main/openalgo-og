"""The Stock Trading page's own routes: filters, NSE data, and the day's list. No orders."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from flask import Blueprint, jsonify, request, session
from flask.typing import ResponseReturnValue

from database import stock_filter_db as store
from limiter import limiter
from services.stock_filter import delivery, details, fundamentals, nse_daily, scan, schedule
from services.stock_filter.clock import iso, now_ist, stored
from services.stock_filter.filters import (
    FILTERS,
    FilterConfigError,
    default_config,
    parse_config,
)
from utils.logging import get_logger
from utils.session import check_session_validity
from utils.trading_calendar import is_trading_day

logger = get_logger(__name__)

stock_trading_bp = Blueprint("stock_trading_bp", __name__, url_prefix="/stock-trading")

_api_limit = limiter.shared_limit("120 per minute", scope="stock_trading_api")


def _error(message: str, code: int) -> ResponseReturnValue:
    return jsonify({"status": "error", "message": message}), code


def _body() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise FilterConfigError("The request could not be read. Reload the page and try again.")
    return payload


def _list_reply(found: dict[str, Any] | None) -> dict[str, Any] | None:
    if found is None:
        return None
    return {
        **found,
        "trade_date": found["trade_date"].isoformat(),
        "scanned_at": iso(found["scanned_at"]),
        "checked_at": iso(found["checked_at"]),
        "attempted_at": iso(found["attempted_at"]),
        "stocks": [{**stock, "joined_at": iso(stock["joined_at"])} for stock in found["stocks"]],
    }


def _file_reply(found: tuple[int, datetime] | None) -> dict[str, Any] | None:
    return None if found is None else {"companies": found[0], "uploaded_at": iso(found[1])}


@stock_trading_bp.route("/api/state", methods=["GET"])
@check_session_validity
@_api_limit
def state() -> ResponseReturnValue:
    """Everything the page shows: settings, NSE's figures, today's list and what is running."""
    user = session["user"]
    now = now_ist()
    problem = None
    try:
        config, enabled = scan.settings_for(user)
    except FilterConfigError:
        logger.exception("Stored stock filters cannot be read")
        config, enabled = default_config(), False
        problem = "Your saved filters could not be read, so the starting set is shown. Save again."
    loaded = store.loaded_dates()
    held = sorted((day for day, shares in loaded.items() if shares > 0), reverse=True)
    newest = nse_daily.newest_expected(now)
    return jsonify(
        {
            "status": "success",
            "data": {
                "config": config.to_dict(),
                "enabled": enabled,
                "settings_problem": problem,
                "filters": [
                    {
                        "id": key,
                        "label": rule.label,
                        "fields": {
                            name: {"min": field.minimum, "max": field.maximum, "whole": field.whole}
                            for name, field in rule.fields.items()
                        },
                    }
                    for key, rule in FILTERS.items()
                ],
                "nse": {
                    "ready": not nse_daily.missing_dates(newest, loaded),
                    "delivery_ready": not delivery.missing(delivery.newest_days(loaded)),
                    "latest": held[0].isoformat() if held else None,
                    "expected": newest.isoformat(),
                    "days": min(len(held), nse_daily.DAYS_NEEDED),
                    "days_needed": nse_daily.DAYS_NEEDED,
                    "problem": schedule.load_problem(),
                },
                "company_file": _file_reply(store.fundamentals_file()),
                "today": now.date().isoformat(),
                "trading_day": is_trading_day(now.date()),
                "list": _list_reply(store.get_list(user, now.date())),
                "running": scan.running_job(),
            },
        }
    )


@stock_trading_bp.route("/api/settings", methods=["PUT"])
@check_session_validity
@_api_limit
def save_settings() -> ResponseReturnValue:
    """Save the filters and whether they run every trading day."""
    try:
        payload = _body()
        enabled = payload.get("enabled")
        if not isinstance(enabled, bool):
            raise FilterConfigError("Run every trading day must be on or off.")
        config = parse_config(payload.get("config"))
    except FilterConfigError as error:
        return _error(str(error), 400)
    store.save_settings(session["user"], config.to_dict(), enabled, stored(now_ist()))
    return jsonify({"status": "success"})


@stock_trading_bp.route("/api/try", methods=["POST"])
@check_session_validity
@_api_limit
def try_filters() -> ResponseReturnValue:
    """Run the filters on the page, saved or not, over NSE's last loaded day."""
    try:
        config = parse_config(_body().get("config"))
    except FilterConfigError as error:
        return _error(str(error), 400)
    try:
        result = scan.try_on_last_day(config, now_ist())
    except (nse_daily.NseDataError, scan.ScanError) as error:
        return _error(str(error), 409)
    return jsonify({"status": "success", "data": result})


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
    """Make today's list again from the saved filters."""
    return _start("scan")


@stock_trading_bp.route("/api/stocks/<int:item_id>", methods=["PATCH"])
@check_session_validity
@_api_limit
def change_stock(item_id: int) -> ResponseReturnValue:
    """Take a stock off today's list, or put it back. Body: ``{"removed": true|false}``."""
    try:
        removed = _body().get("removed")
        if not isinstance(removed, bool):
            raise FilterConfigError("The request could not be read. Reload the page and try again.")
    except FilterConfigError as error:
        return _error(str(error), 400)
    if not store.set_removed(session["user"], item_id, removed):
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
    except (FilterConfigError, fundamentals.FileRefused) as error:
        return _error(str(error), 400)
    store.save_fundamentals(found, stored(now_ist()))
    with_pe = sum(1 for values in found.values() if fundamentals.pe_of(values) is not None)
    return jsonify({"status": "success", "data": {"companies": len(found), "with_pe": with_pe}})
