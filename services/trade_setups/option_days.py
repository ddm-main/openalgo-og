"""NSE's end-of-day file of futures and options: which contracts there were on a past day.

A broker lists only today's contracts, so without this file a past day would be
traded in a contract that was not the nearest one then. NSE publishes one zip
each trading evening, with one CSV in it; the layout was read on 27 December
2026. Volume is in contracts, and open interest in units.
"""

from __future__ import annotations

import csv
import io
import time
import zipfile
import zlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np

from database import trade_setups_db as store
from services.stock_filter.nse_daily import NotPublished, NseDataError, download, long_date
from services.trade_desk.contracts import symbol_of
from utils.logging import get_logger

logger = get_logger(__name__)

FILE_URL = (
    "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
)
#: The indexes with options on NSE. SENSEX options are on BSE.
INDEXES = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")

#: A real file opens to about 8 MB.
_MAX_CSV_BYTES = 80_000_000
_PAUSE_BETWEEN_FILES = 0.5
_COLUMNS = 9


@dataclass(frozen=True, slots=True)
class Listed:
    """One option contract on one day. Prices are zero when it did not trade."""

    symbol: str
    strike: float
    lot: int
    high: float
    low: float
    #: The last traded price. NSE's closing price is an average of the last half hour.
    last: float
    #: Contracts traded that day.
    volume: float
    #: Open interest when the day began.
    open_interest: float


@dataclass(frozen=True, slots=True)
class OptionDay:
    """An index's options on one day, by expiry and by CE or PE, strikes ascending."""

    index: str
    day: date
    index_close: float
    contracts: Mapping[tuple[date, str], Sequence[Listed]]

    def expiries(self) -> list[date]:
        return sorted({expiry for expiry, _kind in self.contracts})


def _row(line: Mapping[str, str]) -> list[float]:
    return [
        date.fromisoformat(line["XpryDt"]).toordinal(),
        float(line["OptnTp"] == "CE"),
        *(
            float(line[name])
            for name in ("StrkPric", "NewBrdLotQty", "HghPric", "LwPric", "LastPric", "TtlTradgVol")
        ),
        float(line["OpnIntrst"]) - float(line["ChngInOpnIntrst"]),
    ]


def parse_file(content: bytes, day: date) -> dict[str, tuple[float, bytes]]:
    """Each index's close and packed contracts in one daily zip.

    Raises:
        NseDataError: When the file is not that day's, or not in the layout known.
    """
    rows: dict[str, list[list[float]]] = {index: [] for index in INDEXES}
    closes: dict[str, float] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            (entry,) = archive.infolist()
            if entry.file_size > _MAX_CSV_BYTES:
                raise NseDataError(
                    "NSE's option file is far larger than usual, so it was not used."
                )
            with archive.open(entry) as raw:
                for line in csv.DictReader(io.TextIOWrapper(raw, encoding="latin-1", newline="")):
                    index = line["TckrSymb"]
                    if index not in rows or line["OptnTp"] not in ("CE", "PE"):
                        continue
                    if line["TradDt"] != day.isoformat():
                        raise NseDataError(
                            f"NSE's option file for {long_date(day)} holds another day's figures, "
                            "so it was not used."
                        )
                    rows[index].append(_row(line))
                    closes[index] = float(line["UndrlygPric"])
    except (zipfile.BadZipFile, KeyError, ValueError, csv.Error) as error:
        logger.exception("NSE's option file for %s could not be read", day)
        raise NseDataError(
            f"NSE's option file for {long_date(day)} could not be read, so it was not used."
        ) from error
    if not rows["NIFTY"]:
        raise NseDataError(
            f"NSE's option file for {long_date(day)} is incomplete, so it was not used."
        )
    return {
        index: (closes[index], zlib.compress(np.array(found, dtype="<f8").tobytes()))
        for index, found in rows.items()
        if found
    }


def _unpack(index: str, day: date, close: float, packed: bytes) -> OptionDay:
    table = np.frombuffer(zlib.decompress(packed), dtype="<f8").reshape(-1, _COLUMNS)
    contracts: dict[tuple[date, str], list[Listed]] = {}
    for expires, call, strike, lot, high, low, last, volume, held in sorted(table.tolist()):
        expiry, kind = date.fromordinal(int(expires)), "CE" if call else "PE"
        symbol = symbol_of(index, expiry, strike, kind)
        contracts.setdefault((expiry, kind), []).append(
            Listed(symbol, strike, int(lot), high, low, last, volume, held)
        )
    return OptionDay(index, day, close, contracts)


def load(
    days: Sequence[date], progress: Callable[[int, int], None]
) -> dict[tuple[str, date], OptionDay]:
    """Every index's options on each day NSE has a file for, downloading what is not saved.

    Raises:
        NseDataError: When NSE cannot be reached or a file cannot be used.
    """
    found: dict[tuple[str, date], OptionDay] = {}
    fetched = 0
    for done, day in enumerate(days):
        progress(done, len(days))
        if store.get_option_day("NIFTY", day) is None:
            if fetched:
                time.sleep(_PAUSE_BETWEEN_FILES)
            fetched += 1
            try:
                store.save_option_days(day, parse_file(fetch_file(day), day))
            except NotPublished:
                continue
        for index in INDEXES:
            saved = store.get_option_day(index, day)
            if saved is not None:
                found[index, day] = _unpack(index, day, *saved)
    return found


def fetch_file(day: date) -> bytes:
    """Download one day's zip."""
    return download(FILE_URL.format(day=day), day)
