"""Checks a trade setup, gives its starting values and describes its settings to the page. No I/O.

What each setting is lives in ``fields``.
"""

from __future__ import annotations

import copy
import math
import re
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date
from typing import Any

from services.trade_setups.fields import (
    CANDLE_MINUTES,
    FORMS,
    LEVEL_RULES,
    MOST_CONFIRMATIONS,
    MOST_PARTIAL_EXITS,
    MOST_SYMBOLS,
    RULES,
    Form,
    Group,
    Setting,
    Values,
)


class SetupError(ValueError):
    """A setting the trader has to correct; the message is written for them.

    Args:
        message: What is wrong and what to do.
        field: Where the setting is in the setup, such as ``exits.stop.value``, so the
            page can show the message beside it. None when no one setting is at fault.
    """

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field


@contextmanager
def _within(part: str) -> Iterator[None]:
    """Put ``part`` in front of the place named by a refusal raised inside the block."""
    try:
        yield
    except SetupError as error:
        error.field = part if error.field is None else f"{part}.{error.field}"
        raise


_HHMM = re.compile(r"\A([01]\d|2[0-3]):([0-5]\d)\Z")
_EARLIEST = "09:15"
_LATEST = "15:25"
_NAME_LENGTH = 60
_MOST_DATES = 60


def minutes_of(hhmm: str) -> int:
    """Minutes since midnight for a checked ``HH:MM``."""
    return int(hhmm[:2]) * 60 + int(hhmm[3:])


def _check_number(value: Any, label: str, setting: Setting) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise SetupError(f"{label} needs a number.")
    if setting.whole and not isinstance(value, int):
        raise SetupError(f"{label} needs a whole number.")
    if not setting.minimum <= value <= setting.maximum:
        raise SetupError(f"{label} must be between {setting.minimum:,g} and {setting.maximum:,g}.")
    return value


def split_symbols(text: str) -> list[str]:
    """The stocks named in a checked list, each once."""
    return list(dict.fromkeys(re.split(r"[\s,]+", text.upper().strip()))) if text.strip() else []


def _check_symbols(value: Any, label: str) -> str:
    if not isinstance(value, str) or len(value) > 2000:
        raise SetupError(f"{label} needs stock names such as RELIANCE, SBIN.")
    names = split_symbols(value)
    wrong = [name for name in names if not re.fullmatch(r"[A-Z0-9&_-]{1,30}", name)]
    if wrong:
        raise SetupError(f"{label}: {wrong[0][:30]} is not a stock name.")
    if len(names) > MOST_SYMBOLS:
        raise SetupError(f"{label}: choose at most {MOST_SYMBOLS} stocks.")
    return ", ".join(names)


def split_dates(text: str) -> list[str]:
    """The dates in a checked list, such as 2027-02-01, each once and in order."""
    return sorted({each for each in re.split(r"[\s,]+", text) if each})


def _check_dates(value: Any, label: str) -> str:
    if not isinstance(value, str) or len(value) > 20 * _MOST_DATES:
        raise SetupError(f"{label} needs dates.")
    days = split_dates(value)
    for day in days:
        try:
            read = date.fromisoformat(day)
        except ValueError:
            raise SetupError(f"{label}: {day[:20]} is not a date.") from None
        # The same day has other spellings, and only this one is looked up.
        if read.isoformat() != day:
            raise SetupError(f"{label}: {day[:20]} is not a date.")
    if len(days) > _MOST_DATES:
        raise SetupError(f"{label}: choose at most {_MOST_DATES} dates.")
    return ", ".join(days)


def _check(value: Any, label: str, setting: Setting) -> Any:
    if setting.kind == "symbols":
        return _check_symbols(value, label)
    if setting.kind == "dates":
        return _check_dates(value, label)
    if setting.kind == "number":
        return _check_number(value, label, setting)
    if setting.kind == "switch":
        if not isinstance(value, bool):
            raise SetupError(f"{label} must be on or off.")
        return value
    if setting.kind == "choice":
        if not isinstance(value, str) or value not in dict(setting.choices):
            words = ", ".join(name for _value, name in setting.choices)
            raise SetupError(f"{label} must be one of: {words}.")
        return value
    return _check_time(value, label)


def _check_time(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _HHMM.match(value):
        raise SetupError(f"{label} needs a time such as 09:30.")
    if not _EARLIEST <= value <= _LATEST:
        raise SetupError(f"{label} must be between {_EARLIEST} and {_LATEST}.")
    return value


def _values(raw: Any, fields: Mapping[str, Setting], title: str) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != set(fields):
        raise SetupError(f"The {title} settings are incomplete. Reload the page.")
    checked = {}
    for name, setting in fields.items():
        with _within(name):
            checked[name] = _check(raw[name], f"{title}: {setting.label}", setting)
    return checked


def _groups(raw: Any, groups: Mapping[str, Group], title: str) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, dict) or set(raw) != set(groups):
        raise SetupError(f"The {title} settings are incomplete. Reload the page.")
    checked = {}
    for key, group in groups.items():
        with _within(key):
            checked[key] = _values(raw[key], group.fields, group.label)
    return checked


def _refuse_crossed(key: str, values: Values) -> None:
    """The pairs of values that only make sense one way round."""
    label = RULES[key].label
    if "fast" in values and values["fast"] >= values["slow"]:
        raise SetupError(f"{label}: the fast length must be shorter than the slow length.", "fast")
    if key in ("rsi", "cci") and values["buy"] < values["sell"]:
        raise SetupError(f"{label}: the buy level must not be below the sell level.", "buy")
    if key == "sar" and values["step"] > values["maximum"]:
        raise SetupError(f"{label}: the step must not be above the maximum.", "step")


def _rule(raw: Any, role: str) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != {"rule", "values"}:
        raise SetupError(f"The {role} is incomplete. Reload the page.")
    key = raw["rule"]
    if not isinstance(key, str) or key not in RULES:
        raise SetupError(f"Choose a rule for the {role}.", "rule")
    with _within("values"):
        values = _values(raw["values"], RULES[key].fields, RULES[key].label)
        _refuse_crossed(key, values)
    return {"rule": key, "values": values}


def _confirmations(raw: Any, candle: str, form: Form) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        raise SetupError("The confirmations are incomplete. Reload the page.")
    if len(raw) > MOST_CONFIRMATIONS:
        raise SetupError(f"Use at most {MOST_CONFIRMATIONS} confirmations.")
    checked = []
    for index, item in enumerate(raw):
        with _within(str(index)):
            checked.append(_confirmation(item, candle, form))
    return checked


def _confirmation(item: Any, candle: str, form: Form) -> dict[str, Any]:
    if not isinstance(item, dict) or set(item) != {"rule", "values", "candle"}:
        raise SetupError("A confirmation is incomplete. Reload the page.")
    rule = _rule({"rule": item["rule"], "values": item["values"]}, "confirmation")
    with _within("candle"):
        size = _check(item["candle"], "Confirmation candle size", form.entry["candle"])
        if CANDLE_MINUTES[size] < CANDLE_MINUTES[candle] or (
            CANDLE_MINUTES[size] % CANDLE_MINUTES[candle]
        ):
            raise SetupError(
                "A confirmation's candle size must be the same as the trigger's or a multiple "
                "of it, such as 15 minutes with 5."
            )
    return {**rule, "candle": size}


def _opposite(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != {"on", "rule", "values"}:
        raise SetupError("The opposite signal exit is incomplete. Reload the page.")
    if not isinstance(raw["on"], bool):
        raise SetupError("The opposite signal exit must be on or off.")
    rule = _rule({"rule": raw["rule"], "values": raw["values"]}, "opposite signal exit")
    if not RULES[rule["rule"]].trigger:
        raise SetupError(
            f"{RULES[rule['rule']].label} has no direction, so it cannot be the opposite signal.",
            "rule",
        )
    return {"on": raw["on"], **rule}


def _partial(raw: Any, fields: Mapping[str, Setting]) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != {"on", "parts", "stop_to_entry"}:
        raise SetupError("The partial exit settings are incomplete. Reload the page.")
    if not isinstance(raw["on"], bool) or not isinstance(raw["stop_to_entry"], bool):
        raise SetupError("Partial exit must be on or off.")
    parts = raw["parts"]
    if not isinstance(parts, list) or not 1 <= len(parts) <= MOST_PARTIAL_EXITS:
        raise SetupError(f"Partial exit takes 1 to {MOST_PARTIAL_EXITS} parts.")
    checked: list[dict[str, Any]] = []
    for index, part in enumerate(parts):
        with _within(f"parts.{index}"):
            checked.append(_values(part, fields, "Partial exit"))
            if index and checked[index]["at_pct"] <= checked[index - 1]["at_pct"]:
                raise SetupError(
                    "Partial exit: each part needs a larger gain than the one before.", "at_pct"
                )
    if sum(part["share_pct"] for part in checked) > 99:
        raise SetupError(
            "Partial exit: the parts must add up to less than 100%.",
            f"parts.{len(checked) - 1}.share_pct",
        )
    return {"on": raw["on"], "parts": checked, "stop_to_entry": raw["stop_to_entry"]}


def _check_opening_range(entry: Mapping[str, Any], opposite: Mapping[str, Any]) -> None:
    """An opening range must be made of whole candles, or its high would be guessed."""
    used = [
        ("entry.trigger", entry["trigger"], entry["candle"]),
        *(
            (f"entry.confirmations.{index}", rule, rule["candle"])
            for index, rule in enumerate(entry["confirmations"])
        ),
        ("exits.opposite", opposite, entry["candle"]),
    ]
    for place, rule, candle in used:
        if rule["rule"] == "opening_range" and (rule["values"]["minutes"] % CANDLE_MINUTES[candle]):
            raise SetupError(
                "Opening range breakout: the first minutes must be a multiple of the candle "
                "size, such as 15 minutes with 5-minute candles.",
                f"{place}.values.minutes",
            )


def _check_times(times: Values, keep: Values) -> None:
    if times["first_entry"] >= times["last_entry"]:
        raise SetupError("The last entry must be after the first entry.", "times.last_entry")
    if times["last_entry"] >= times["square_off"]:
        raise SetupError(
            "Every trade must be closed after the last entry, so choose a later time.",
            "times.square_off",
        )
    if keep["on"] and not times["first_entry"] < keep["at"] < times["square_off"]:
        raise SetupError(
            "Keep a winning trade for swing: decide after the first entry and before every trade "
            "is closed.",
            "exits.keep.at",
        )
    if times["pause"] and times["pause_from"] >= times["pause_to"]:
        raise SetupError("The pause must end after it starts.", "times.pause_to")
    if not any(times[day] for day in ("mon", "tue", "wed", "thu", "fri")):
        raise SetupError("Choose at least one day to trade on.", "times.mon")


def _check_exits(setup: Mapping[str, Any]) -> None:
    exits = setup["exits"]
    if exits["stop"]["type"] == "percent" and exits["stop"]["value"] >= 100:
        raise SetupError("Stop loss: the percent must be below 100.", "exits.stop.value")
    entry = setup["entry"]
    if exits["stop"]["type"] == "range" and entry["trigger"]["rule"] != "opening_range":
        raise SetupError(
            "A stop at the opening range needs Opening range breakout as the trigger.",
            "exits.stop.type",
        )
    if entry["needed"] > len(entry["confirmations"]):
        raise SetupError("More confirmations are needed than you have added.", "entry.needed")
    if entry.get("stocks") == "chosen" and not split_symbols(entry["symbols"]):
        raise SetupError(
            "Name at least one stock, or use the day's list from your filters.", "entry.symbols"
        )
    lock = setup["limits"].get("lock", {"on": False})
    if lock["on"] and lock["keep"] >= lock["reach"]:
        raise SetupError(
            "Lock a profit: the amount to keep must be below the amount to reach.",
            "limits.lock.keep",
        )


def most_in_one(quantity: Values) -> float:
    """The most rupees one stock may take."""
    if quantity["most_by"] == "rupees":
        return float(quantity["most_in_one_rupees"])
    return float(quantity["capital"] * quantity["most_in_one_pct"] / 100)


def risk_of(quantity: Values) -> float | None:
    """The most rupees a trade may lose, or None when its quantity does not come from risk."""
    if quantity["method"] == "risk":
        return float(quantity["risk"])
    if quantity["method"] == "risk_pct":
        return float(quantity["capital"] * quantity["risk_pct"] / 100)
    return None


def _check_way_in(setup: Mapping[str, Any]) -> None:
    """How a trade may open: at a crossing, and again after a stop loss."""
    entry, per_stock = setup["entry"], setup["limits"].get("per_stock", {"on": False})
    if entry.get("when") == "cross" and entry["trigger"]["rule"] not in LEVEL_RULES:
        names = ", ".join(rule.label for key, rule in RULES.items() if key in LEVEL_RULES)
        raise SetupError(
            f"Entering as soon as the price crosses works with these: {names}.", "entry.when"
        )
    again = entry.get("again", 0)
    if again and per_stock["on"] and per_stock["count"] <= again:
        raise SetupError(
            f"To enter again {again} times after a stop loss, allow at least {again + 1} trades in "
            "the same stock under Daily limits.",
            "limits.per_stock.count",
        )


def _check_quantity(quantity: Values) -> None:
    if quantity.get("least_value", 0) > most_in_one(quantity):
        raise SetupError(
            "The smallest trade is larger than the most money in one stock, so no trade could "
            "open.",
            "quantity.least_value",
        )


def parse_name(raw: Any) -> str:
    """The name a setup is saved under."""
    name = raw.strip() if isinstance(raw, str) else ""
    if not name:
        raise SetupError("Give the strategy a name.", "name")
    if len(name) > _NAME_LENGTH or not name.isprintable():
        raise SetupError(f"Keep the name to {_NAME_LENGTH} characters on one line.", "name")
    return name


def _check_option(option: Values, setup: Mapping[str, Any]) -> None:
    least, most = option["premium_min"], option["premium_max"]
    if most and least > most:
        raise SetupError(
            "The lowest option price must not be above the highest.", "option.premium_min"
        )
    if option["flip"] and not setup["exits"]["opposite"]["on"]:
        raise SetupError(
            "To open a trade the other way, turn on Opposite signal under Exit.", "option.flip"
        )
    quantity = setup["quantity"]
    by_risk = quantity["method"] in ("risk", "risk_pct")
    if by_risk and option["judge_by"] == "index":
        raise SetupError(
            "Quantity from risk needs the stop loss measured on the option price, because an "
            "index level does not say what the option loses.",
            "option.judge_by",
        )
    if quantity["most_charges_pct"] and option["judge_by"] == "index":
        raise SetupError(
            "Skipping a trade for its charges needs the target measured on the option price, "
            "because an index level does not say what the option makes.",
            "option.judge_by",
        )
    if setup["exits"]["partial"]["on"] and not by_risk and quantity["lots"] < 2:  # noqa: PLR2004 - half of one lot cannot be sold
        raise SetupError("Partial exit needs at least 2 lots.", "quantity.lots")


def _refuse_rules(setup: Mapping[str, Any], form: Form) -> None:
    entry = setup["entry"]
    places = {
        "entry.trigger": entry["trigger"],
        **{f"entry.confirmations.{at}": rule for at, rule in enumerate(entry["confirmations"])},
        "exits.opposite": setup["exits"]["opposite"],
    }
    for place, used in places.items():
        if used["rule"] in form.without_rules:
            raise SetupError(
                f"{RULES[used['rule']].label} {form.why_without}.",
                f"{place}.rule",
            )


def parse_setup(raw: Any, kind: str = "stock") -> dict[str, Any]:
    """Check a whole setup of one kind from the page or the database.

    Raises:
        SetupError: Naming the setting that is wrong.
    """
    form = FORMS[kind]
    parts = {"entry", "exits", "limits", "quantity", "times"}
    if form.option is not None:
        parts.add("option")
    if not isinstance(raw, dict) or set(raw) != parts:
        raise SetupError("The strategy is incomplete. Reload the page.")
    entry_raw, exits_raw, limits_raw = raw["entry"], raw["exits"], raw["limits"]
    if not all(isinstance(part, dict) for part in (entry_raw, exits_raw, limits_raw)):
        raise SetupError("The strategy is incomplete. Reload the page.")
    entry_rest = {k: v for k, v in entry_raw.items() if k not in ("trigger", "confirmations")}
    exits_rest = {k: v for k, v in exits_raw.items() if k not in ("opposite", "partial")}
    setup: dict[str, Any] = {}
    with _within("entry"):
        entry = _values(entry_rest, form.entry, "Entry")
        with _within("trigger"):
            trigger = _rule(entry_raw.get("trigger"), "trigger")
            if not RULES[trigger["rule"]].trigger:
                raise SetupError(
                    f"{RULES[trigger['rule']].label} has no direction, so it can only confirm a "
                    "trade.",
                    "rule",
                )
        with _within("confirmations"):
            confirmations = _confirmations(entry_raw.get("confirmations"), entry["candle"], form)
        setup["entry"] = {**entry, "trigger": trigger, "confirmations": confirmations}
    with _within("exits"):
        setup["exits"] = _groups(exits_rest, form.exits, "exit")
        with _within("opposite"):
            setup["exits"]["opposite"] = _opposite(exits_raw.get("opposite"))
        with _within("partial"):
            setup["exits"]["partial"] = _partial(exits_raw.get("partial"), form.partial)
    with _within("limits"):
        setup["limits"] = _groups(limits_raw, form.limits, "daily limit")
    with _within("quantity"):
        setup["quantity"] = _values(raw["quantity"], form.quantity, "Quantity")
    with _within("times"):
        setup["times"] = _values(raw["times"], form.times, "Times")
    _refuse_rules(setup, form)
    _check_opening_range(setup["entry"], setup["exits"]["opposite"])
    if "square_off" in form.times:
        _check_times(setup["times"], setup["exits"].get("keep", {"on": False}))
    _check_exits(setup)
    _check_way_in(setup)
    if "most_by" in form.quantity:
        _check_quantity(setup["quantity"])
    if form.option is not None:
        with _within("option"):
            setup["option"] = _values(raw["option"], form.option, "Option")
        _check_option(setup["option"], setup)
    return setup


# --- Starting values -------------------------------------------------------


def _defaults(fields: Mapping[str, Setting]) -> dict[str, Any]:
    return {name: setting.default for name, setting in fields.items()}


def rule_with(key: str, **changes: Any) -> dict[str, Any]:
    """A rule at its starting values, with some changed."""
    return {"rule": key, "values": {**_defaults(RULES[key].fields), **changes}}


def starting_setup(trigger: str = "opening_range", kind: str = "stock") -> dict[str, Any]:
    """A setup at its starting values: the trigger, confirmed by Supertrend."""
    form = FORMS[kind]
    candle = form.entry["candle"].default
    setup = {
        "entry": {
            **_defaults(form.entry),
            "trigger": rule_with(trigger),
            "confirmations": [{**rule_with("supertrend"), "candle": candle}],
        },
        "exits": {
            **{key: _defaults(group.fields) for key, group in form.exits.items()},
            "opposite": {"on": False, **rule_with("supertrend")},
            "partial": {
                "on": False,
                "parts": [_defaults(form.partial)],
                "stop_to_entry": True,
            },
        },
        "limits": {key: _defaults(group.fields) for key, group in form.limits.items()},
        "quantity": _defaults(form.quantity),
        "times": _defaults(form.times),
    }
    if form.option is not None:
        setup["option"] = _defaults(form.option)
    return setup


def starting_setups(kind: str) -> dict[str, dict[str, Any]]:
    """The setups a trader starts with."""
    if kind == "swing":
        # A setup must name its stocks; NIFTY 50's largest are there to be changed.
        swing = starting_setup("average_cross", kind)
        swing["entry"]["symbols"] = "HDFCBANK, ICICIBANK, INFY, RELIANCE, TCS"
        return {"EMA 10/50 with Supertrend, daily": swing}
    opening, averages = starting_setup("opening_range", kind), starting_setup("average_cross", kind)
    if kind == "stock":
        for setup in (opening, averages):
            # Smaller trades than this are mostly charges.
            setup["quantity"].update(least_value=5000, most_charges_pct=25)
        # An average crosses often on nothing; a busy candle says others traded on it too.
        averages["entry"]["confirmations"].append({**rule_with("volume"), "candle": "5m"})
    return {"Opening range with Supertrend": opening, "EMA 10/50 with Supertrend": averages}


def _own_at_limit(limits: Any, start: Mapping[str, Any]) -> Any:
    """Limits saved when one choice held for all of them, with that choice given to each."""
    if not isinstance(limits, dict) or "at_limit" not in limits:
        return limits
    rest = {name: group for name, group in limits.items() if name != "at_limit"}
    return {
        name: {"at_limit": limits["at_limit"], **group}
        if isinstance(group, dict) and "at_limit" in start.get(name, {})
        else group
        for name, group in {**{name: {} for name in start}, **rest}.items()
    }


def _without_dropped(stored: Mapping[str, Any], dropped: Iterable[str]) -> dict[str, Any]:
    """A stored setup without the settings its kind no longer has. The stored one is not changed."""
    kept = copy.deepcopy(dict(stored))
    for place in dropped:
        *way, name = place.split(".")
        inside: Any = kept
        for step in way:
            inside = inside.get(step) if isinstance(inside, dict) else None
        if isinstance(inside, dict):
            inside.pop(name, None)
    return kept


def complete(stored: Mapping[str, Any], kind: str = "stock") -> dict[str, Any]:
    """A stored setup as its kind has it now.

    A setting added since it was saved is at its starting value, and one taken away is left out.
    """
    start = starting_setup("average_cross", kind)
    stored = _without_dropped(stored, FORMS[kind].dropped)
    stored["limits"] = _own_at_limit(stored.get("limits"), start["limits"])
    whole: dict[str, Any] = {}
    for part, defaults in start.items():
        given = stored.get(part)
        if not isinstance(given, dict):
            # Left as it is, so the check that follows refuses it instead of replacing it.
            return dict(stored)
        whole[part] = {**defaults, **given}
        for name, inner in given.items():
            if part in ("exits", "limits") and isinstance(inner, dict) and name in defaults:
                whole[part][name] = {**defaults[name], **inner}
    return whole


# --- For the page ----------------------------------------------------------


def _describe(fields: Mapping[str, Setting]) -> list[dict[str, Any]]:
    # A list, because the server sorts the names of a JSON object.
    return [
        {
            "id": name,
            "label": setting.label,
            "kind": setting.kind,
            "default": setting.default,
            "min": setting.minimum,
            "max": setting.maximum,
            "whole": setting.whole,
            "unit": setting.unit,
            "choices": [{"value": value, "label": label} for value, label in setting.choices],
            "when": (
                None
                if setting.when is None
                else {"field": setting.when[0], "values": list(setting.when[1])}
            ),
        }
        for name, setting in fields.items()
    ]


def _describe_groups(groups: Mapping[str, Group]) -> list[dict[str, Any]]:
    return [
        {
            "id": key,
            "label": group.label,
            "detail": group.detail,
            "fields": _describe(group.fields),
        }
        for key, group in groups.items()
    ]


def describe(kind: str = "stock") -> dict[str, Any]:
    """Every setting of one kind of setup, in the order the page shows them."""
    form = FORMS[kind]
    return {
        "entry": _describe(form.entry),
        "rules": [
            {
                "id": key,
                "label": rule.label,
                "detail": rule.detail,
                "trigger": rule.trigger,
                "fields": _describe(rule.fields),
            }
            for key, rule in RULES.items()
            if key not in form.without_rules
        ],
        "exits": _describe_groups(form.exits),
        "partial": _describe(form.partial),
        "limits": _describe_groups(form.limits),
        "quantity": _describe(form.quantity),
        "times": _describe(form.times),
        "option": None if form.option is None else _describe(form.option),
        "most_confirmations": MOST_CONFIRMATIONS,
        "most_partial_exits": MOST_PARTIAL_EXITS,
    }


__all__ = [
    "CANDLE_MINUTES",
    "FORMS",
    "MOST_SYMBOLS",
    "RULES",
    "SetupError",
    "complete",
    "describe",
    "minutes_of",
    "most_in_one",
    "parse_name",
    "parse_setup",
    "risk_of",
    "rule_with",
    "split_dates",
    "split_symbols",
    "starting_setup",
    "starting_setups",
]
