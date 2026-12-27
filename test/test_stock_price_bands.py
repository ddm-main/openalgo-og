"""NSE's list of daily price limits: read, saved once a day and kept when NSE cannot be reached."""

from __future__ import annotations

import math
from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest

from database import stock_filter_db as store
from services.stock_filter import price_bands
from services.stock_filter.clock import IST
from services.stock_filter.nse_daily import NseDataError

MORNING = datetime(2026, 12, 24, 8, 30, tzinfo=IST)


class Nse:
    """NSE's site and the clock."""

    def __init__(self) -> None:
        self.now = MORNING
        self.asked = 0
        self.file: bytes | None = sheet(AAA="20", BBB="No Band")

    def download(self, url: str, _day: object) -> bytes:
        assert url == price_bands.FILE_URL
        self.asked += 1
        if self.file is None:
            raise NseDataError("NSE could not be reached.")
        return self.file


def sheet(**bands: str) -> bytes:
    """A file as NSE writes it, long enough to be whole."""
    filler = {f"S{number}": "20" for number in range(price_bands._FEWEST)}
    rows = [f"{symbol},EQ,{symbol} LTD,{band},-" for symbol, band in {**filler, **bands}.items()]
    head = "Symbol,Series,Security Name,Band,Remarks"
    return "\n".join([head, "AAA,BE,AAA LTD,5,-", *rows]).encode()


@pytest.fixture
def nse(monkeypatch: pytest.MonkeyPatch) -> Iterator[Nse]:
    store.init_db()
    fake = Nse()
    monkeypatch.setattr(price_bands, "_tried", None)
    monkeypatch.setattr(price_bands, "download", fake.download)
    monkeypatch.setattr(price_bands, "now_ist", lambda: fake.now)

    def wipe() -> None:
        store.db_session.query(store.NsePriceBand).delete()
        store.db_session.commit()
        store.db_session.remove()

    wipe()
    yield fake
    wipe()


def test_only_ordinary_shares_are_read_and_no_band_is_no_limit(nse):
    bands = price_bands.current()
    assert (bands["AAA"], bands["BBB"]) == (20, math.inf)
    assert "CCC" not in bands


@pytest.mark.parametrize("content", [b"", b"<html>Busy</html>", sheet(AAA="wide"), sheet()[:2000]])
def test_a_file_that_is_wrong_or_cut_short_is_refused(content):
    with pytest.raises(NseDataError):
        price_bands.parse(content)


def test_the_list_is_downloaded_once_a_day(nse):
    price_bands.current()
    nse.now += timedelta(hours=5)
    price_bands.current()
    assert nse.asked == 1
    nse.now += timedelta(days=1)
    nse.file = sheet(AAA="5")
    assert price_bands.current()["AAA"] == 5
    assert nse.asked == 2


def test_the_last_list_is_kept_when_nse_cannot_be_reached(nse):
    price_bands.current()
    nse.now += timedelta(days=1)
    nse.file = None
    assert price_bands.current()["AAA"] == 20
    # Not asked again at once, so a reading of 30 stocks does not wait 30 times.
    price_bands.current()
    assert nse.asked == 2
    nse.now += timedelta(minutes=31)
    price_bands.current()
    assert nse.asked == 3


def test_nothing_is_made_up_when_no_list_was_ever_saved(nse):
    nse.file = None
    assert price_bands.current() == {}
