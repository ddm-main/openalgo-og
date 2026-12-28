"""What past tests found, in short: for the list of tests, for one day, and for each setup."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from functools import lru_cache
from typing import Any

from database import trade_desk_db
from database import trade_setups_db as store
from services.trade_setups.results import date_of, day_of
from services.trade_setups.settings import complete

#: The figures of a setup that a list shows.
_FIGURES = ("trades", "wins", "win_rate", "net", "charges", "profit_factor", "largest_fall")


def _brief(name: str, found: Mapping[str, Any]) -> dict[str, Any]:
    return {"name": name, **{figure: found["all"][figure] for figure in _FIGURES}}


def shorten(result: Mapping[str, Any]) -> dict[str, Any]:
    """A result without its trades: each setup's figures, all of them at once, and each day."""
    setups = result["setups"]
    # Setups tested together are judged as they would run: at once, sharing the money.
    whole = result.get("together") or (setups[0] if setups else None)
    return {
        "from": result["from"],
        "to": result["to"],
        "days": result["days"],
        "stocks": result["stocks"],
        "setups": [_brief(setup["name"], setup) for setup in setups],
        "all": None if whole is None else _brief("", whole),
        "by_day": [] if whole is None else whole["days"],
    }


@lru_cache(maxsize=2 * store.KEEP_TESTS)
def _short(user_id: str, test_id: int, _finished_at: datetime) -> dict[str, Any] | None:
    """A finished test in short. It never changes, and the time it finished tells apart two
    tests that had one id, which a deleted test can leave behind."""
    test = store.get_test(user_id, test_id)
    return None if test is None or not test["result"] else shorten(test["result"])


def summary(user_id: str, test: Mapping[str, Any]) -> dict[str, Any] | None:
    """What a test found, or None for one that found nothing."""
    if test["status"] != "done" or test["finished_at"] is None:
        return None
    return _short(user_id, test["id"], test["finished_at"])


def finished(user_id: str, kind: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """The finished tests of one kind that traded setups as they are, newest first, in short."""
    found = []
    for test in store.list_tests(user_id):
        if test["request"].get("kind", "stock") != kind or test["request"].get("compare"):
            continue
        short = summary(user_id, test)
        if short is not None:
            found.append((test, short))
    return found


def on_day(user_id: str, kind: str, day: date) -> list[dict[str, Any]]:
    """What past tests traded on a day: each setup once, from the newest test that covers the day."""
    wanted, seen, rows = day.isoformat(), set(), []
    for test, short in finished(user_id, kind):
        new = [setup["name"] for setup in short["setups"] if setup["name"] not in seen]
        if not new or wanted not in {row["date"] for row in short["by_day"]}:
            continue
        whole = store.get_test(user_id, test["id"])
        if whole is None or not whole["result"]:
            continue
        for setup in whole["result"]["setups"]:
            if setup["name"] in new:
                seen.add(setup["name"])
                trades = [trade for trade in setup["trades"] if date_of(day_of(trade)) == wanted]
                rows.append({"test_id": test["id"], "setup": setup["name"], "trades": trades})
    return rows


def records(user_id: str, kind: str, today: date) -> dict[int, dict[str, Any]]:
    """Each saved setup's own results: today's, all of them in each mode, and its newest past test."""
    traded = trade_desk_db.records(user_id)
    of_today = trade_desk_db.records(user_id, datetime.combine(today, datetime.min.time()))
    tests = [pair for pair in finished(user_id, kind) if not pair[0]["request"].get("replay")]
    found = {}
    for setup in store.list_setups(user_id, kind):
        config = complete(setup["config"], kind)
        test = next(
            (
                {
                    **figures,
                    "id": row["id"],
                    "from": short["from"],
                    "to": short["to"],
                    "days": short["days"],
                    # A setup changed since then may do otherwise.
                    "changed": complete(asked["config"], kind) != config,
                }
                for row, short in tests
                for figures, asked in zip(short["setups"], row["request"]["setups"], strict=True)
                if figures["name"] == setup["name"]
            ),
            None,
        )
        found[setup["id"]] = {
            "test": test,
            "sandbox": traded.get((setup["id"], "sandbox")),
            "live": traded.get((setup["id"], "live")),
            "today": {mode: of_today.get((setup["id"], mode)) for mode in ("sandbox", "live")},
        }
    return found
