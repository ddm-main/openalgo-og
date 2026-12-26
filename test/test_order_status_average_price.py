"""An order's average price counts every fill, by its quantity."""

import pytest

from services.orderstatus_service import _average_fill_price


@pytest.mark.parametrize(
    "fills,expected",
    [
        ([(75, 100.0), (150, 100.5), (75, 101.2)], 100.55),
        ([("75", "100"), ("25", "104")], 101.0),
        ([(None, 99.5)], 99.5),
        ([(10, None)], 0.0),
    ],
)
def test_the_average_price_is_weighted_by_quantity(fills, expected):
    trades = [{"quantity": quantity, "average_price": price} for quantity, price in fills]
    assert _average_fill_price(trades) == expected
