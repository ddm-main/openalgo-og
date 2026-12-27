"""Picks the option a signal on an index buys: a call for a buy signal, a put for a sell signal."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from services.risk import Side
from services.trade_desk.market import Price, contract, prices
from services.trade_setups.settings import minutes_of

#: Each index's option exchange and the exchange its own price comes from.
INDEXES = {
    "NIFTY": ("NFO", "NSE_INDEX"),
    "BANKNIFTY": ("NFO", "NSE_INDEX"),
    "FINNIFTY": ("NFO", "NSE_INDEX"),
    "MIDCPNIFTY": ("NFO", "NSE_INDEX"),
    "SENSEX": ("BFO", "BSE_INDEX"),
}

#: Strikes each side of the index looked at when the option price decides.
NEAR = 25


class NoContract(Exception):
    """No option fits; the message is written for the trader."""


@dataclass(frozen=True, slots=True)
class Contract:
    symbol: str
    exchange: str
    lot: int
    price: Price


def expiries(index: str, today: date) -> list[date]:
    """The expiry days of an index's options from today on, nearest first."""
    from database.symbol import SymToken, db_session

    exchange = INDEXES[index][0]
    rows = (
        db_session.query(SymToken.expiry)
        .filter(
            SymToken.exchange == exchange,
            SymToken.name == index,
            SymToken.instrumenttype.in_(("CE", "PE")),
        )
        .distinct()
    )
    days = {datetime.strptime(text, "%d-%b-%y").date() for (text,) in rows if text}  # noqa: DTZ007 - a date has no zone
    return sorted(day for day in days if day >= today)


def choose_expiry(choice: str, days: Sequence[date]) -> date:
    if not days:
        raise NoContract("Your broker's option list is not downloaded. Open Master Contract.")
    if choice == "nearest":
        return days[0]
    if choice == "next":
        if len(days) == 1:
            raise NoContract("There is no expiry after the nearest one.")
        return days[1]
    first = days[0]
    return max(day for day in days if (day.year, day.month) == (first.year, first.month))


def entry_is_over(option: Mapping[str, Any], expiry: date, now: datetime) -> bool:
    """Whether it is too late to buy an option that expires today."""
    minute = now.hour * 60 + now.minute
    return expiry == now.date() and minute > minutes_of(option["last_entry_expiry"])


def may_buy_now(symbol: str, option: Mapping[str, Any], now: datetime) -> bool:
    """Whether more of an option may be bought: not after the last entry time of its expiry day."""
    expires_today = symbol.startswith(f"{option['index']}{now.strftime('%d%b%y').upper()}")
    return not (expires_today and entry_is_over(option, now.date(), now))


def _code(value: float) -> str:
    return f"{value:g}" if value % 1 else str(int(value))


def symbol_of(index: str, expiry: date, strike: float, kind: str) -> str:
    return f"{index}{expiry.strftime('%d%b%y').upper()}{_code(strike)}{kind}"


def refuse(option: Mapping[str, Any], symbol: str, price: Price) -> None:
    least, most = option["premium_min"], option["premium_max"]
    if (least and price.last < least) or (most and price.last > most):
        raise NoContract(f"{symbol} costs {price.last:g}, outside the prices you allow.")
    if option["min_volume"] and (price.volume or 0) < option["min_volume"]:
        raise NoContract(f"{symbol} has traded too little today.")
    if option["min_oi"] and (price.open_interest or 0) < option["min_oi"]:
        raise NoContract(f"{symbol} has too little open interest.")


def nearest(strikes: Sequence[float], index_price: float) -> int:
    """The place of the strike closest to the index."""
    return min(range(len(strikes)), key=lambda at: abs(strikes[at] - index_price))


def at_distance(
    option: Mapping[str, Any], side: Side, strikes: Sequence[float], index_price: float
) -> int:
    """The place of the strike a setup asks for by its distance from the index.

    Raises:
        NoContract: When the list of strikes does not reach that far.
    """
    at = nearest(strikes, index_price) + option["steps"] * (1 if side is Side.BUY else -1)
    if not 0 <= at < len(strikes):
        raise NoContract("There is no strike that far from the index.")
    return at


def pick(
    option: Mapping[str, Any], side: Side, index_price: float, now: datetime, api_key: str
) -> Contract:
    """The option to buy now.

    Raises:
        NoContract: When none fits what the setup allows.
    """
    from services.option_symbol_service import get_available_strikes

    index, kind = option["index"], "CE" if side is Side.BUY else "PE"
    exchange = INDEXES[index][0]
    expiry = choose_expiry(option["expiry"], expiries(index, now.date()))
    if entry_is_over(option, expiry, now):
        raise NoContract("It is past your last entry time for expiry day.")
    strikes = get_available_strikes(index, expiry.strftime("%d%b%y").upper(), kind, exchange)
    if not strikes:
        raise NoContract("Your broker's option list is not downloaded. Open Master Contract.")
    if option["strike"] == "distance":
        at = at_distance(option, side, strikes, index_price)
        symbols = [symbol_of(index, expiry, strikes[at], kind)]
    else:
        middle = nearest(strikes, index_price)
        near = strikes[max(0, middle - NEAR) : middle + NEAR + 1]
        symbols = [symbol_of(index, expiry, strike, kind) for strike in near]
    found = prices([(symbol, exchange) for symbol in symbols], api_key)
    if not found:
        raise NoContract("Your broker sent no option prices.")
    (symbol, _exchange), price = min(
        found.items(), key=lambda item: abs(item[1].last - option["premium"])
    )
    refuse(option, symbol, price)
    return Contract(symbol, exchange, contract((symbol, exchange))[1], price)
