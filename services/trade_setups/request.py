"""What a past test is asked to do: which setups, days and stocks. No I/O."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any

from services.stock_filter.clock import now_ist
from services.trade_setups.settings import MOST_SYMBOLS, SetupError, complete, parse_setup
from utils.trading_calendar import is_trading_day, prev_trading_day

MOST_DAYS = 60
MOST_REPLAY_DAYS = 5
#: A swing replay goes on a day at a time, so it can hold more of them.
MOST_REPLAY_SWING_DAYS = 60
#: Of those, how many come before the day chosen, so its trades are played to their end.
REPLAY_SWING_DAYS_BEFORE = 20
#: Fewer days than this leave too few to keep apart when entry rules are compared.
FEWEST_COMPARED_DAYS = 30
#: Fewer days than this leave too few trades to learn from. Option prices are kept only since the
#: last expiry, so an option setup has fewer still.
FEWEST_IMPROVED_DAYS = 10
FEWEST_OPTION_DAYS = 3
#: A swing test reads one candle a day, so it can go back further.
MOST_SWING_DAYS = 500
MOST_SETUPS = 4
_EPOCH = date(1970, 1, 1)


def day_number(day: date) -> int:
    return (day - _EPOCH).days


def trading_days(count: int, now: datetime, last: date | None = None) -> list[date]:
    """The ``count`` trading days up to ``last``, else up to the last one over, oldest first."""
    day = last or now.date()
    if last is None and (not is_trading_day(day) or now.hour < 16):
        day = prev_trading_day(day)
    days = [day]
    while len(days) < count:
        days.append(prev_trading_day(days[-1]))
    return days[::-1]


@dataclass(frozen=True, slots=True)
class TestRequest:
    """What to test: named setups, the days, and which stocks."""

    setups: Mapping[str, Mapping[str, Any]]
    days: int
    #: Stocks for every setup, or empty to use the ones each setup names.
    symbols: tuple[str, ...]
    worse_pct: float
    kind: str = "stock"
    #: The last day to test, or None for the last one that is over.
    last_day: date | None = None
    #: Whether each day is told minute by minute.
    replay: bool = False
    #: Whether the one setup is tried with every entry rule.
    compare: bool = False
    #: Whether changes its own trades speak for are tried on the one setup.
    improve: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            # A list, because the server sorts the names of a JSON object.
            "setups": [{"name": name, "config": dict(cfg)} for name, cfg in self.setups.items()],
            "days": self.days,
            "symbols": list(self.symbols),
            "worse_pct": self.worse_pct,
            "kind": self.kind,
            "last_day": None if self.last_day is None else self.last_day.isoformat(),
            "replay": self.replay,
            "compare": self.compare,
            "improve": self.improve,
        }


def restored(stored: Mapping[str, Any]) -> TestRequest:
    """The request of a test that was saved while it ran.

    Raises:
        SetupError: When a setup in it can no longer be read.
        KeyError: When it was saved by a version that kept less.
    """
    kind, last_day = stored["kind"], stored["last_day"]
    return TestRequest(
        {row["name"]: parse_setup(complete(row["config"], kind), kind) for row in stored["setups"]},
        stored["days"],
        tuple(stored["symbols"]),
        stored["worse_pct"],
        kind,
        None if last_day is None else date.fromisoformat(last_day),
        stored["replay"],
        stored["compare"],
        stored.get("improve", False),
    )


def replay_of(tested: Mapping[str, Any], days: Sequence[str], day: str) -> TestRequest:
    """The request that plays one day of a finished test back, with the test's own settings.

    A swing trade runs over many days, so its test is played from ``REPLAY_SWING_DAYS_BEFORE``
    days before the day to some weeks after it. ``days`` are the days of the test, oldest first.

    Raises:
        SetupError: When the day is not in the test, or the test can no longer be read.
    """
    if day not in days:
        raise SetupError("That day is not in this test. Choose another day.")
    try:
        asked = restored(tested)
    except KeyError:
        raise SetupError(
            "This test was saved by an older version. Run the test again to play its days."
        ) from None
    played = [day]
    if asked.kind == "swing":
        first = max(0, days.index(day) - REPLAY_SWING_DAYS_BEFORE)
        played = list(days[first : first + MOST_REPLAY_SWING_DAYS])
    return replace(
        asked,
        days=len(played),
        last_day=date.fromisoformat(played[-1]),
        replay=True,
        improve=False,
    )


def parse_symbols(raw: Any) -> tuple[str, ...]:
    """The stocks a trader typed, each once, in order."""
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise SetupError("The list of stocks could not be read. Reload the page.")
    symbols = tuple(dict.fromkeys(item.strip().upper() for item in raw if item.strip()))
    if len(symbols) > MOST_SYMBOLS:
        raise SetupError(f"Choose at most {MOST_SYMBOLS} stocks.")
    return symbols


def parse_request(
    raw: Mapping[str, Any],
    setups: Mapping[str, Mapping[str, Any]],
    kind: str = "stock",
    now: datetime | None = None,
) -> TestRequest:
    """Check a test's own settings. ``setups`` have been checked already."""
    if not 1 <= len(setups) <= MOST_SETUPS:
        raise SetupError(f"Choose 1 to {MOST_SETUPS} strategies to test.")
    days, worse = raw.get("days"), raw.get("worse_pct")
    most = MOST_SWING_DAYS if kind == "swing" else MOST_DAYS
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= most:
        raise SetupError(f"Test between 1 and {most} trading days.")
    if isinstance(worse, bool) or not isinstance(worse, (int, float)) or not 0 <= worse <= 5:
        raise SetupError("The allowance for a worse price must be between 0 and 5%.")
    replay, compare = raw.get("replay", False), raw.get("compare", False)
    if not isinstance(replay, bool) or not isinstance(compare, bool) or (replay and compare):
        raise SetupError("The request could not be read. Reload the page and try again.")
    longest = MOST_REPLAY_SWING_DAYS if kind == "swing" else MOST_REPLAY_DAYS
    if replay and days > longest:
        raise SetupError(f"A replay of these strategies takes up to {longest} days.")
    if kind == "option" and compare:
        raise SetupError("Trying every entry rule is for stock strategies.")
    if compare and (len(setups) != 1 or days < FEWEST_COMPARED_DAYS):
        raise SetupError(
            f"Choose one strategy and at least {FEWEST_COMPARED_DAYS} trading days to try every "
            "entry rule."
        )
    improve = raw.get("improve", False)
    if not isinstance(improve, bool) or (improve and (replay or compare)):
        raise SetupError("The request could not be read. Reload the page and try again.")
    fewest = FEWEST_OPTION_DAYS if kind == "option" else FEWEST_IMPROVED_DAYS
    if improve and (len(setups) != 1 or days < fewest):
        raise SetupError(
            f"Choose one strategy and at least {fewest} trading days to look for improvements."
        )
    last_day = _last_day(raw.get("last_day"), days, now or now_ist())
    symbols = parse_symbols(raw.get("symbols"))
    if kind == "option" and symbols:
        raise SetupError(
            "An option strategy trades the index it names, so no stocks can be chosen."
        )
    return TestRequest(
        setups, days, symbols, float(worse), kind, last_day, replay, compare, improve
    )


def _last_day(raw: Any, days: int, now: datetime) -> date | None:
    """The day a test ends on, when the trader chose one."""
    if raw is None:
        return None
    try:
        day = date.fromisoformat(raw)
    except (TypeError, ValueError):
        raise SetupError("Choose the day again. It could not be read.") from None
    known = trading_days(MOST_DAYS, now)
    if day not in known:
        raise SetupError(
            f"Choose a trading day that is over, from {known[0]:%d %b %Y} to {known[-1]:%d %b %Y}."
        )
    if known.index(day) + 1 < days:
        raise SetupError(f"There are not {days} trading days before that day to test.")
    return day
