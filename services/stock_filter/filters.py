"""Which stocks belong on the day's list. No I/O: every input is an argument.

A filter that cannot be judged because its value is missing does not pass, so a
stock is never listed on a number nobody had.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, cast

Side = Literal["buy", "sell"]
#: The list of the day for intraday trades, and the one for trades kept for days.
Kind = Literal["stock", "swing"]
KINDS: tuple[Kind, ...] = ("stock", "swing")

CRORE = 10_000_000

#: Trading days the average volume is taken over.
AVERAGE_DAYS = 30

#: A share listed for fewer days than this has no average worth comparing with.
MIN_HISTORY_DAYS = 20

#: The most trading days a filter can look back over.
MOST_DAYS_BACK = 60


class FilterConfigError(ValueError):
    """A setting the trader has to correct; the message is written for them.

    Args:
        message: What is wrong and what to do.
        field: The setting, such as ``price.min`` or ``scan_time``, so the page can show the
            message beside it. None when no one setting is at fault.
    """

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field


@dataclass(frozen=True, slots=True)
class Field:
    """One number a filter takes, with the range it accepts."""

    default: float
    minimum: float
    maximum: float
    whole: bool = False


@dataclass(frozen=True, slots=True)
class FilterRule:
    """A filter the trader can turn on, and the numbers it takes."""

    label: str
    on: bool
    fields: Mapping[str, Field]


FILTERS: dict[str, FilterRule] = {
    "price": FilterRule(
        "Price", True, {"min": Field(50, 0, 1_000_000), "max": Field(5000, 0, 1_000_000)}
    ),
    "day_change": FilterRule("Day change", True, {"min_pct": Field(5, 0, 100)}),
    "volume": FilterRule("Volume", True, {"times": Field(1, 0.1, 100)}),
    "market_cap": FilterRule("Market cap", True, {"min_crore": Field(1000, 0, 100_000_000)}),
    "gap": FilterRule("Gap at open", False, {"min_pct": Field(2, 0, 100)}),
    "year_range": FilterRule(
        "Near the 52-week high or low", False, {"within_pct": Field(5, 0, 100)}
    ),
    "traded_value": FilterRule(
        "Average traded value", True, {"min_crore": Field(10, 0, 1_000_000)}
    ),
    "moving_average": FilterRule(
        "Moving average", False, {"days": Field(20, 2, MOST_DAYS_BACK, whole=True)}
    ),
    "trend": FilterRule(
        "Trend",
        False,
        {"min_pct": Field(5, 0, 500), "days": Field(20, 2, MOST_DAYS_BACK, whole=True)},
    ),
    "delivery": FilterRule("Delivery percentage", False, {"min_pct": Field(40, 0, 100)}),
    "pe": FilterRule("P/E", False, {"max": Field(40, 0.1, 10_000)}),
    "fno_only": FilterRule("F&O stocks only", False, {}),
}

#: What only a swing list asks, because it is made from the last close and then held to today's price.
SWING_FILTERS: dict[str, FilterRule] = {
    "strongest": FilterRule("Only the strongest", True, {"most": Field(20, 1, 200, whole=True)}),
    "falling_today": FilterRule("Falling today", True, {"max_pct": Field(5, 0.1, 100)}),
}

#: These say which companies to look at, not how they move, so both lists use the same ones.
SHARED = ("price", "market_cap", "traded_value", "delivery", "pe", "fno_only")


def rules_for(kind: Kind) -> dict[str, FilterRule]:
    """The filters of one list, in the order the page shows them."""
    return {**FILTERS, **SWING_FILTERS} if kind == "swing" else FILTERS


#: A swing list starts from a stock that has been rising for weeks, not from one day's jump.
_SWING_START: dict[str, dict[str, Any]] = {
    "day_change": {"on": False},
    "volume": {"on": False},
    "year_range": {"on": True, "within_pct": 10},
    "moving_average": {"on": True, "days": 50},
    "trend": {"on": True, "min_pct": 10},
}

DIRECTIONS = ("both", "buy", "sell")

_HHMM = re.compile(r"\A([01]\d|2[0-3]):([0-5]\d)\Z")
_EARLIEST = "09:20"
_LATEST = "15:15"


@dataclass(frozen=True, slots=True)
class FilterConfig:
    """The checked settings: what to filter on, and when.

    A swing list is made from the closing prices of the day before and only to
    buy. It is held to today's price when the intraday list is updated, so its
    own times are not used.
    """

    filters: Mapping[str, Mapping[str, Any]]
    direction: str
    scan_time: str
    last_entry_time: str
    recheck_minutes: int

    def on(self, key: str) -> bool:
        return self.filters[key]["on"] is True

    def number(self, key: str, field: str) -> float:
        return cast(float, self.filters[key][field])

    def to_dict(self) -> dict[str, Any]:
        return {
            "filters": {key: dict(value) for key, value in self.filters.items()},
            "direction": self.direction,
            "scan_time": self.scan_time,
            "last_entry_time": self.last_entry_time,
            "recheck_minutes": self.recheck_minutes,
        }


def default_config(kind: Kind = "stock") -> FilterConfig:
    start = _SWING_START if kind == "swing" else {}
    return FilterConfig(
        filters={
            key: {
                "on": rule.on,
                **{name: field.default for name, field in rule.fields.items()},
                **start.get(key, {}),
            }
            for key, rule in rules_for(kind).items()
        },
        direction="buy" if kind == "swing" else "both",
        scan_time="09:30",
        last_entry_time="14:30",
        recheck_minutes=60,
    )


def _number(value: Any, label: str, field: Field, place: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise FilterConfigError(f"{label} needs a number.", place)
    if field.whole and not isinstance(value, int):
        raise FilterConfigError(f"{label} needs a whole number.", place)
    if not field.minimum <= value <= field.maximum:
        raise FilterConfigError(
            f"{label} must be between {field.minimum:,g} and {field.maximum:,g}.", place
        )
    return value


def _time(value: Any, label: str, place: str) -> str:
    if not isinstance(value, str) or not _HHMM.match(value):
        raise FilterConfigError(f"{label} needs a time such as 09:30.", place)
    if not _EARLIEST <= value <= _LATEST:
        raise FilterConfigError(f"{label} must be between {_EARLIEST} and {_LATEST}.", place)
    return value


def _filter(key: str, rule: FilterRule, raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != {"on", *rule.fields}:
        raise FilterConfigError(f"The {rule.label} filter is incomplete. Reload the page.")
    if not isinstance(raw["on"], bool):
        raise FilterConfigError(f"The {rule.label} filter must be on or off.")
    return {
        "on": raw["on"],
        **{
            name: _number(raw[name], rule.label, field, f"{key}.{name}")
            for name, field in rule.fields.items()
        },
    }


def parse_config(raw: Any, kind: Kind = "stock") -> FilterConfig:
    """Check a settings object from the page or the database.

    Raises:
        FilterConfigError: Naming the setting that is wrong.
    """
    expected = {"filters", "direction", "scan_time", "last_entry_time", "recheck_minutes"}
    if not isinstance(raw, dict) or set(raw) != expected:
        raise FilterConfigError("The filter settings are incomplete. Reload the page.")
    given, rules = raw["filters"], rules_for(kind)
    if not isinstance(given, dict) or set(given) != set(rules):
        raise FilterConfigError("The list of filters is incomplete. Reload the page.")
    filters = {key: _filter(key, rule, given[key]) for key, rule in rules.items()}
    if not any(filters[key]["on"] for key in FILTERS):
        raise FilterConfigError("Turn on at least one filter.")
    if filters["price"]["min"] > filters["price"]["max"]:
        raise FilterConfigError("The lowest price is above the highest price.", "price.min")
    if raw["direction"] not in DIRECTIONS:
        raise FilterConfigError("Choose buy, sell or both.")
    if kind == "swing" and raw["direction"] != "buy":
        raise FilterConfigError("A stock kept for days can only be bought. Choose buy.")
    scan_time = _time(raw["scan_time"], "Scan time", "scan_time")
    last_entry_time = _time(raw["last_entry_time"], "Last update", "last_entry_time")
    if last_entry_time <= scan_time:
        raise FilterConfigError("The last update must be after the scan time.", "last_entry_time")
    minutes = _number(
        raw["recheck_minutes"],
        "Update the list every",
        Field(60, 5, 120, whole=True),
        "recheck_minutes",
    )
    return FilterConfig(filters, raw["direction"], scan_time, last_entry_time, int(minutes))


def parse_both(raw: Any) -> dict[Kind, FilterConfig]:
    """Check the settings of both lists as the page sends them: ``{"stock": ..., "swing": ...}``.

    Raises:
        FilterConfigError: Naming the setting that is wrong, a swing list's own as
            ``swing.trend.days``.
    """
    if not isinstance(raw, dict) or set(raw) != set(KINDS):
        raise FilterConfigError("The filter settings are incomplete. Reload the page.")
    day = parse_config(raw["stock"])
    try:
        swing = parse_config(raw["swing"], "swing")
    except FilterConfigError as error:
        field = None if error.field is None else f"swing.{error.field}"
        raise FilterConfigError(str(error), field) from None
    if any(day.filters[key] != swing.filters[key] for key in SHARED):
        raise FilterConfigError(
            "The filters for every stock must be the same for both lists. Reload the page."
        )
    return {"stock": day, "swing": swing}


def days_back(config: FilterConfig) -> int:
    """The trading days before the day judged that these filters look at."""
    asked = [
        int(config.number(key, "days")) for key in ("moving_average", "trend") if config.on(key)
    ]
    return max([AVERAGE_DAYS, *asked])


@dataclass(frozen=True, slots=True)
class DailyFigures:
    """What NSE's daily files say about one share."""

    symbol: str
    name: str
    market_cap: float | None
    average_volume: float | None
    average_traded_value: float | None
    moving_average: float | None
    high_52w: float | None
    low_52w: float | None
    in_fno: bool
    #: Share of the last trading day's volume that was delivered.
    delivery_pct: float | None = None
    #: From the trader's own file; None for a company making a loss.
    pe: float | None = None
    #: The closing price the Trend filter measures from.
    trend_close: float | None = None


@dataclass(frozen=True, slots=True)
class Quote:
    """Today's prices and volume so far."""

    price: float
    previous_close: float
    open: float | None
    volume: float


def _percent_from(price: float, base: float) -> float:
    """The move from ``base`` in percent, rounded so an exact 5% is not read as just over it."""
    return round((price - base) / base * 100, 6)


def day_change_pct(quote: Quote) -> float:
    return _percent_from(quote.price, quote.previous_close)


def side_of(quote: Quote, config: FilterConfig) -> Side | None:
    """The side a stock is listed for: up to buy, down to sell; None when neither applies."""
    change = day_change_pct(quote)
    if change == 0:
        return None
    side: Side = "buy" if change > 0 else "sell"
    return side if config.direction in ("both", side) else None


def passes_daily(daily: DailyFigures, config: FilterConfig) -> bool:
    """The filters that need no live price, used to choose which stocks to ask the broker for."""
    if config.on("market_cap") and not (
        daily.market_cap is not None
        and daily.market_cap > config.number("market_cap", "min_crore") * CRORE
    ):
        return False
    if config.on("traded_value") and not (
        daily.average_traded_value is not None
        and daily.average_traded_value > config.number("traded_value", "min_crore") * CRORE
    ):
        return False
    if config.on("delivery") and not (
        daily.delivery_pct is not None and daily.delivery_pct > config.number("delivery", "min_pct")
    ):
        return False
    if config.on("pe") and not (daily.pe is not None and daily.pe <= config.number("pe", "max")):
        return False
    return daily.in_fno or not config.on("fno_only")


def _gap_passes(quote: Quote, side: Side, minimum: float) -> bool:
    if quote.open is None:
        return False
    gap = _percent_from(quote.open, quote.previous_close)
    return (gap if side == "buy" else -gap) > minimum


def _year_range_passes(daily: DailyFigures, quote: Quote, side: Side, within: float) -> bool:
    if side == "buy":
        return daily.high_52w is not None and _percent_from(quote.price, daily.high_52w) >= -within
    return daily.low_52w is not None and _percent_from(quote.price, daily.low_52w) <= within


def _moving_average_passes(daily: DailyFigures, quote: Quote, side: Side) -> bool:
    if daily.moving_average is None:
        return False
    if side == "buy":
        return quote.price > daily.moving_average
    return quote.price < daily.moving_average


def trend_pct(daily: DailyFigures, quote: Quote) -> float | None:
    """How far the price has moved over the Trend filter's days, in percent."""
    return None if not daily.trend_close else _percent_from(quote.price, daily.trend_close)


def _trend_passes(daily: DailyFigures, quote: Quote, side: Side, minimum: float) -> bool:
    moved = trend_pct(daily, quote)
    return moved is not None and (moved if side == "buy" else -moved) > minimum


def _passes_for(daily: DailyFigures, quote: Quote, side: Side, config: FilterConfig) -> bool:
    """Whether a price passes the filters that name one, for a side."""
    change = day_change_pct(quote)
    checks = {
        "price": config.number("price", "min") <= quote.price <= config.number("price", "max"),
        "day_change": (change if side == "buy" else -change)
        > config.number("day_change", "min_pct"),
        "gap": _gap_passes(quote, side, config.number("gap", "min_pct")),
        "year_range": _year_range_passes(
            daily, quote, side, config.number("year_range", "within_pct")
        ),
        "moving_average": _moving_average_passes(daily, quote, side),
        "trend": _trend_passes(daily, quote, side, config.number("trend", "min_pct")),
    }
    return all(passed for key, passed in checks.items() if config.on(key))


def side_before_volume(daily: DailyFigures, quote: Quote, config: FilterConfig) -> Side | None:
    """The side a stock passes every filter but volume for, or None."""
    side = side_of(quote, config)
    if side is None or not passes_daily(daily, config):
        return None
    return side if _passes_for(daily, quote, side, config) else None


def swing_side(daily: DailyFigures, quote: Quote, config: FilterConfig) -> Side | None:
    """``buy`` when a stock passes every swing filter but volume, whichever way its last day went."""
    return (
        "buy" if passes_daily(daily, config) and _passes_for(daily, quote, "buy", config) else None
    )


def volume_passes(volume: float, average: float | None, config: FilterConfig) -> bool:
    """Whether today's volume is above the average it is compared with."""
    if not config.on("volume"):
        return True
    return (
        average is not None and average > 0 and volume > average * config.number("volume", "times")
    )
