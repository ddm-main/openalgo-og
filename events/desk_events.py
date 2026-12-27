"""Events the running trade setups raise for the trader's alert channels."""

from dataclasses import dataclass

from utils.event_bus import Event

#: The topic a setup's own trades are published on.
SETUP_TRADE_TOPIC = "trade_desk.trade"
#: The topic the day's result is published on.
SETUP_DAY_TOPIC = "trade_desk.day"


@dataclass
class SetupTradeEvent(Event):
    """A setup opened or closed a trade, with its reason and amounts.

    Attributes:
        username: The trader it is for.
        setup: The setup's name.
        mode: ``sandbox`` or ``live``.
        opened: Whether the trade was opened; otherwise it, or a part, was closed.
        more: Whether more was bought of a trade already open.
        text: What happened and why, in one line.
    """

    topic: str = SETUP_TRADE_TOPIC
    username: str = ""
    setup: str = ""
    mode: str = ""
    opened: bool = False
    more: bool = False
    text: str = ""


@dataclass
class SetupDayEvent(Event):
    """What every setup of a trader did on a day that is over.

    Attributes:
        username: The trader it is for.
        lines: The day's trades, profit and reasons, one line each.
    """

    topic: str = SETUP_DAY_TOPIC
    username: str = ""
    lines: tuple[str, ...] = ()
