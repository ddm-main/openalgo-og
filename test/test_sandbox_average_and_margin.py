"""Figures the Sandbox, the margin reply and the portfolio page used to lose."""

from decimal import Decimal
from types import SimpleNamespace

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import sandbox.fund_manager as fund_manager
from broker.zerodha.mapping.margin_data import parse_margin_response
from database.sandbox_db import SandboxPositions
from portfolio.analytics import max_drawdown
from utils.mpp_slab import round_to_tick_size


def test_a_position_keeps_an_average_below_a_paisa(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'sandbox.db'}")
    SandboxPositions.__table__.create(engine)
    average = Decimal("30400") / 3 / 100
    with sessionmaker(bind=engine)() as session:
        session.add(
            SandboxPositions(
                user_id="trader",
                symbol="SBIN",
                exchange="NSE",
                product="MIS",
                quantity=300,
                average_price=average,
            )
        )
        session.commit()
        stored = session.query(SandboxPositions.average_price).scalar()
    engine.dispose()
    assert stored == Decimal("101.33333333")


def test_margin_scales_with_the_contract_value(monkeypatch):
    funds = fund_manager.FundManager("trader")
    monkeypatch.setattr(funds, "_get_leverage", lambda *_a: Decimal("10"))
    monkeypatch.setattr(
        fund_manager, "get_symbol_info", lambda *_a: SimpleNamespace(contract_value=0.01)
    )
    margin, _ = funds.calculate_margin_required("X", "MCX", "NRML", 100, 3000, "BUY")
    assert margin == Decimal("300")


def test_a_contract_with_no_value_counts_as_one(monkeypatch):
    funds = fund_manager.FundManager("trader")
    monkeypatch.setattr(funds, "_get_leverage", lambda *_a: Decimal("10"))
    monkeypatch.setattr(
        fund_manager, "get_symbol_info", lambda *_a: SimpleNamespace(contract_value=None)
    )
    margin, _ = funds.calculate_margin_required("X", "MCX", "NRML", 100, 3000, "BUY")
    assert margin == Decimal("30000")


def test_a_basket_margin_reply_carries_both_totals():
    reply = parse_margin_response(
        {
            "status": "success",
            "data": {"initial": {"total": 258139.0}, "final": {"total": 191119.0}},
        }
    )
    assert reply["data"]["total_margin_required"] == 191119.0
    assert reply["data"]["initial_margin_required"] == 258139.0


def test_a_reply_without_an_initial_total_does_not_invent_one():
    reply = parse_margin_response({"status": "success", "data": {"final": {"total": 191119.0}}})
    assert "initial_margin_required" not in reply["data"]


@pytest.mark.parametrize(
    "returns,expected",
    [([-0.05, 0.0], -0.05), ([-0.1, -0.1], -0.19), ([0.1, -0.5, 0.2], -0.5), ([0.1, 0.2], 0.0)],
)
def test_the_drawdown_counts_from_the_money_put_in(returns, expected):
    assert max_drawdown(pd.Series(returns)) == pytest.approx(expected)


@pytest.mark.parametrize(
    "price,tick,expected",
    [(0.072624, 0.0001, 0.0726), (83.1271, 0.0025, 83.1275), (102.0111, 0.05, 102.0)],
)
def test_a_price_keeps_its_tick(price, tick, expected):
    assert round_to_tick_size(price, tick) == expected
