"""Order-pricing rows with their expected values, from the exchange tick rule and the published protection slabs.

The slabs are restated from docs/design/31-utils-functionalities/README.md,
not read from ``utils/mpp_slab.py``: a change to the policy must change this
table too. ``python -m evals.math.vectors`` writes ``data/orders.json``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from evals.math import reference

#: Upper price bound (exclusive) and protection percent, in order.
EQUITY_SLABS: tuple[tuple[float, str], ...] = ((100.0, "2"), (500.0, "1"), (float("inf"), "0.5"))
OPTION_SLABS: tuple[tuple[float, str], ...] = (
    (10.0, "5"),
    (100.0, "3"),
    (500.0, "2"),
    (float("inf"), "1"),
)

TICK_ROWS: tuple[tuple[float, float], ...] = (
    (102.0111, 0.05),
    (24000.03, 0.05),
    (24000.025, 0.05),
    (99.994, 0.01),
    (3456.78, 0.1),
    (68000.37, 0.5),
    (15234.7, 1.0),
    (0.0, 0.05),
    (83.1271, 0.0025),
    (83.12625, 0.0025),
    (1.23456, 0.0005),
    (0.072624, 0.0001),
    (0.123456, 0.0001),
    (0.0725, 0.0025),
    (0.0175, 0.0025),
)

PROTECTED_ROWS: tuple[tuple[float, str, str, float], ...] = (
    (100.0, "EQ", "BUY", 0.05),
    (99.5, "EQ", "BUY", 0.05),
    (250.0, "EQ", "SELL", 0.05),
    (1200.0, "FUT", "SELL", 0.05),
    (24567.85, "FUT", "BUY", 0.05),
    (5.0, "CE", "BUY", 0.05),
    (9.95, "PE", "SELL", 0.05),
    (50.0, "PE", "BUY", 0.05),
    (300.0, "CE", "SELL", 0.05),
    (812.35, "CE", "BUY", 0.05),
    (2450.6, "EQ", "BUY", 0.1),
    (5320.0, "FUT", "SELL", 1.0),
)


def percent(price: float, kind: str) -> Decimal:
    slabs = OPTION_SLABS if kind in ("CE", "PE") else EQUITY_SLABS
    return next(Decimal(share) for bound, share in slabs if price < bound)


def protected(price: float, kind: str, action: str, tick: float) -> float:
    share = percent(price, kind) / 100
    target = Decimal(repr(price)) * (1 + share if action == "BUY" else 1 - share)
    nearest = reference.nearest_tick(float(target), tick)
    if len(nearest) != 1:
        raise ValueError(f"{price} {kind} {action} lands on a tie; pick another row")
    return float(nearest[0])


#: A trade setup's share orders, worked out by hand. Capital is 1,00,000 with at most
#: 20% in one stock, so one trade never costs more than 20,000.
SETUP_SHARES = [
    # 500 at risk over 5 a share is 100 shares, and 20,000 buys 200.
    {"by": {"method": "risk", "risk": 500}, "price": 100, "stop": 95, "free": 1e5, "expected": 100},
    # 500 over 2 is 250 shares, cut to the 200 that 20,000 buys.
    {"by": {"method": "risk", "risk": 500}, "price": 100, "stop": 98, "free": 1e5, "expected": 200},
    # The same for a sell, whose stop is above.
    {
        "by": {"method": "risk", "risk": 500},
        "price": 100,
        "stop": 105,
        "free": 1e5,
        "expected": 100,
    },
    # 20,000 at 333 is 60.06 shares.
    {
        "by": {"method": "money", "money": 20000},
        "price": 333,
        "stop": 330,
        "free": 1e5,
        "expected": 60,
    },
    {
        "by": {"method": "fixed", "shares": 30},
        "price": 100,
        "stop": 99,
        "free": 1e5,
        "expected": 30,
    },
    # Only 5,000 of the capital is not in other trades.
    {
        "by": {"method": "fixed", "shares": 100},
        "price": 100,
        "stop": 99,
        "free": 5000,
        "expected": 50,
    },
    {
        "by": {"method": "fixed", "shares": 1},
        "price": 100,
        "stop": 99,
        "free": 99.99,
        "expected": 0,
    },
]

#: Whole lots of 75 for an option bought at 150 with a stop at 120, so a lot can lose 2,250.
SETUP_LOTS = [
    {"by": {"method": "risk", "risk": 4500}, "expected": 150},
    {"by": {"method": "risk", "risk": 4499}, "expected": 75},
    {"by": {"method": "risk", "risk": 2249}, "expected": 0},
    {"by": {"method": "fixed", "lots": 3}, "expected": 225},
]

#: Where a trade's stop loss and target go. ATR is 1.5 where it is used.
SETUP_LEVELS = [
    {
        "side": "BUY",
        "price": 200,
        "stop": ["percent", 1],
        "target": ["multiple", 2],
        "expected": [198, 204],
    },
    {
        "side": "SELL",
        "price": 200,
        "stop": ["percent", 1],
        "target": ["multiple", 2],
        "expected": [202, 196],
    },
    {
        "side": "BUY",
        "price": 500,
        "stop": ["points", 7.5],
        "target": ["percent", 3],
        "expected": [492.5, 515],
    },
    {
        "side": "SELL",
        "price": 100,
        "stop": ["atr", 2],
        "target": ["points", 4],
        "expected": [103, 96],
    },
]

#: The worst price a limit order accepts, this many percent past the signal's price.
SETUP_LIMITS = [
    {"side": "BUY", "price": 100, "percent": 0.1, "expected": 100.1},
    {"side": "SELL", "price": 2450, "percent": 0.2, "expected": 2445.1},
]


def table() -> dict[str, Any]:
    return {
        "about": "Prices with the tick multiples nearest to them (two at an exact tie), and market orders with the protected limit the published slabs give, and a trade setup's quantity, stop loss, target and limit price. Written by python -m evals.math.vectors.",
        "tick_rounding": [
            {
                "price": price,
                "tick": tick,
                "nearest": [float(v) for v in reference.nearest_tick(price, tick)],
            }
            for price, tick in TICK_ROWS
        ],
        "protected_price": [
            {
                "ltp": ltp,
                "type": kind,
                "action": action,
                "tick": tick,
                "expected": protected(ltp, kind, action, tick),
            }
            for ltp, kind, action, tick in PROTECTED_ROWS
        ],
        "setup_shares": SETUP_SHARES,
        "setup_lots": SETUP_LOTS,
        "setup_levels": SETUP_LEVELS,
        "setup_limits": SETUP_LIMITS,
    }
