"""Clears a trader's Sandbox account, for every page that offers it."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal

from database.sandbox_db import (
    SandboxConfig,
    SandboxDailyPnL,
    SandboxFunds,
    SandboxHoldings,
    SandboxOrders,
    SandboxPositions,
    SandboxTrades,
    db_session,
)
from services.stock_filter.clock import IST
from utils.logging import get_logger

logger = get_logger(__name__)

_CLEARED = (SandboxOrders, SandboxTrades, SandboxPositions, SandboxHoldings, SandboxDailyPnL)
_ZERO = Decimal("0.00")


def pause_engines() -> dict[str, bool]:
    """Stop the sandbox execution engine and square-off scheduler if they run.

    Returns:
        Which of the two were running, for :func:`resume_engines`.
    """
    from sandbox.execution_thread import is_execution_engine_running, stop_execution_engine
    from sandbox.squareoff_thread import is_squareoff_scheduler_running, stop_squareoff_scheduler

    paused = {
        "engine": is_execution_engine_running(),
        "scheduler": is_squareoff_scheduler_running(),
    }
    if paused["engine"]:
        stop_execution_engine()
    if paused["scheduler"]:
        stop_squareoff_scheduler()
    return paused


def resume_engines(paused: Mapping[str, bool]) -> None:
    """Start again what :func:`pause_engines` stopped, if analyze mode is still on."""
    try:
        from database.settings_db import get_analyze_mode

        if not get_analyze_mode():
            logger.info("Analyze mode was switched off during the reset; engines stay stopped")
            return
        if paused.get("engine"):
            from sandbox.execution_thread import start_execution_engine

            start_execution_engine()
        if paused.get("scheduler"):
            from sandbox.squareoff_thread import start_squareoff_scheduler

            start_squareoff_scheduler()
    except Exception:
        logger.exception("Could not restart the sandbox engines after the reset")


def _keep_as_starting(capital: Decimal) -> None:
    row = SandboxConfig.query.filter_by(config_key="starting_capital").first()
    if row is None:
        db_session.add(SandboxConfig(config_key="starting_capital", config_value=str(capital)))
    else:
        row.config_value = str(capital)


def wipe_account(user_id: str, starting_capital: str | Decimal, *, keep: bool = False) -> None:
    """Delete a user's sandbox orders, trades, positions, holdings and P&L; reset funds.

    One transaction: either all of it is cleared or none of it is. The first
    DELETE takes the database's write lock and it is held to the commit, so no
    other writer can land between the funds read below and the reset of it.

    Args:
        user_id: Whose account.
        starting_capital: The money it starts with again.
        keep: Whether that also becomes the saved starting capital.
    """
    capital = Decimal(starting_capital)
    try:
        for table in _CLEARED:
            gone = table.query.filter_by(user_id=user_id).delete()
            logger.info("Sandbox reset: %s rows removed from %s", gone, table.__tablename__)
        if keep:
            _keep_as_starting(capital)
        fund = SandboxFunds.query.filter_by(user_id=user_id).first()
        if fund is None:
            fund = SandboxFunds(user_id=user_id)
            db_session.add(fund)
        fund.total_capital = capital
        fund.available_balance = capital
        fund.used_margin = _ZERO
        fund.unrealized_pnl = _ZERO
        fund.realized_pnl = _ZERO
        fund.today_realized_pnl = _ZERO
        fund.total_pnl = _ZERO
        fund.total_charges = _ZERO
        fund.today_charges = _ZERO
        fund.last_reset_date = datetime.now(IST)
        fund.reset_count = (fund.reset_count or 0) + 1
        db_session.commit()
    except Exception:
        db_session.rollback()
        logger.exception("The Sandbox account could not be cleared")
        raise
    logger.info("The Sandbox account was cleared")
