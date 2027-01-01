"""Asks the trader's own AI models about a trade before it is placed.

The rules decide first, and only a trade they allow is asked about. The AI answers take, smaller or
skip, so it can make a trade smaller or refuse it, never larger or different. Exits never ask.

A question runs on a thread of its own, because the pass that asks also watches every open trade's
stop loss and must not wait. ``ask`` returns None until there is an answer, and the next pass calls
it again. An AI that fails, or is silent too long, is passed over for the next one.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Hashable
from dataclasses import dataclass, field, replace
from typing import Any

from database import agent_db
from utils import real_threading
from utils.db_sessions import remove_all_scoped_sessions
from utils.logging import get_logger

logger = get_logger(__name__)

TAKE, SMALLER, SKIP = "take", "smaller", "skip"
#: The answers from the least careful to the most.
_CARE = (TAKE, SMALLER, SKIP)
#: Seconds one AI may take before the next one is asked.
WAIT = 20
#: Questions out at once. Free plans allow only a few a minute.
_AT_ONCE = 3
#: Seconds an answer is kept: longer than any signal may wait to be traded.
_KEPT = 1800
_LONGEST_REASON = 200

INSTRUCTIONS = """You check one trade in the Indian stock market before it is placed. Fixed rules \
have already allowed it. You cannot change it or make it larger. Judge only from the facts given:
- whether the recent candles and volume support the side of the trade,
- whether the entry comes late, after most of the move is done,
- whether the stop loss is further away than the usual size of a candle,
- whether the target can be reached in the time left,
- whether NIFTY moves with the trade or against it, and how high the signal scores,
- whether the charges take a large part of the target.
Answer "take" when the facts support the trade, "smaller" when they are mixed (half the size is \
then traded), and "skip" when they are against it. A fact that is missing is not a reason to skip.
Reply with JSON only: {"answer": "take", "reason": "one short plain sentence"}"""


#: Why a trade was not placed when the AIs did not answer.
UNANSWERED = "no AI answered the check. Look at your models under Agent, Models."


class NoAnswer(Exception):
    """Too few AIs answered the question."""


@dataclass(frozen=True, slots=True)
class Opinion:
    """What an AI said about a trade."""

    answer: str
    reason: str
    #: The name of the model that said it.
    by: str


@dataclass(slots=True)
class _Reply:
    """What the thread that asks one model leaves behind."""

    done: Any = field(default_factory=real_threading.Event)
    opinion: Opinion | None = None


@dataclass(slots=True)
class _Seat:
    """One of the opinions a question needs, from the first model that gives one."""

    reply: _Reply | None = None
    #: When the model being asked now was asked.
    since: float = 0.0


@dataclass(slots=True)
class _Question:
    prompt: str
    #: The models still to be asked, the default first. No model is asked twice.
    models: list[int]
    asked_at: float
    seats: list[_Seat]
    over: bool = False


_lock = real_threading.Lock()
#: Every question asked lately, by what it is about.
_questions: dict[Hashable, _Question] = {}


def models() -> list[int]:
    """The models that can be asked, the default first. An engine answers only in a chat."""
    return [
        row["id"]
        for row in agent_db.list_models(enabled_only=True)
        if row["provider_kind"] != agent_db.ENGINE_PROVIDER_KIND
    ]


def can_ask(needed: int = 1) -> bool:
    """Whether enough models have what they need to be asked, such as their key."""
    from services.agent import builder

    usable = 0
    for model_id in models():
        try:
            builder.resolve_model(model_id)
        except builder.AgentBuildError:
            continue
        usable += 1
        if usable >= needed:
            return True
    return False


def read(text: str, by: str) -> Opinion | None:
    """The answer in a model's reply, or None when it gave none that can be used."""
    try:
        said = json.loads(text[text.index("{") : text.rindex("}") + 1])
    except ValueError:
        return None
    answer, reason = said.get("answer"), said.get("reason")
    if answer not in (TAKE, SMALLER, SKIP) or not isinstance(reason, str) or not reason.strip():
        return None
    return Opinion(answer, " ".join(reason.split())[:_LONGEST_REASON], by)


def _call(model_id: int, prompt: str) -> Opinion | None:
    # The agent's libraries load on the first question, not with the app.
    from services.agent import builder, usage_ledger
    from services.agent.compaction import ask_once

    resolved = builder.resolve_model(model_id)
    model = builder.build_model(resolved, reasoning_effort="off")
    if hasattr(model, "request_params"):
        model.request_params = {**(model.request_params or {}), "timeout": WAIT}
    text = ask_once(
        model,
        instructions=INSTRUCTIONS,
        prompt=prompt,
        conversation_id=None,
        source=usage_ledger.SOURCE_YOU,
        kind=usage_ledger.TRADE_CHECK,
    )
    opinion = read(text, resolved.display_name)
    if opinion is None:
        logger.warning("%s gave no usable answer about a trade", resolved.display_name)
    return opinion


def _answer(model_id: int, prompt: str, reply: _Reply) -> None:
    try:
        reply.opinion = _call(model_id, prompt)
    except Exception:
        logger.exception("AI model %s could not be asked about a trade", model_id)
    finally:
        reply.done.set()
        remove_all_scoped_sessions()


def _heard(question: _Question, seat: _Seat) -> Opinion | None:
    """A seat's opinion, asking the next model when the last one gave none. Holds ``_lock``."""
    reply = seat.reply
    if reply is not None:
        if reply.done.is_set() and reply.opinion is not None:
            return reply.opinion
        if not reply.done.is_set() and time.monotonic() - seat.since < WAIT:
            return None
    if not question.models:
        question.over = True
        raise NoAnswer
    model_id = question.models.pop(0)
    seat.reply, seat.since = _Reply(), time.monotonic()
    real_threading.Thread(
        target=_answer,
        args=(model_id, question.prompt, seat.reply),
        name="trade-check",
        daemon=True,
    ).start()
    return None


def _look(question: _Question) -> Opinion | None:
    """A question's answer once every seat has one. Holds ``_lock``."""
    said = [opinion for seat in question.seats if (opinion := _heard(question, seat)) is not None]
    return _together(said) if len(said) == len(question.seats) else None


def _together(said: list[Opinion]) -> Opinion:
    """Several opinions as one: the most careful answer counts, with the names of who gave it."""
    careful = max(said, key=lambda one: _CARE.index(one.answer))
    return replace(careful, by=" and ".join(one.by for one in said if one.answer == careful.answer))


def _waiting(question: _Question) -> bool:
    return not question.over and any(
        seat.reply is None or seat.reply.opinion is None for seat in question.seats
    )


def ask(about: Hashable, facts: Callable[[], str], needed: int = 1) -> Opinion | None:
    """The AI's opinion on a trade, or None while it is awaited; call again for it.

    Args:
        about: What the question is about. The same trade gives the same question.
        facts: Works out what the AI is told. Called only for a new question.
        needed: How many AIs must answer. The most careful of their answers counts.

    Raises:
        NoAnswer: When every model was asked and too few answered, or there are too few.
    """
    with _lock:
        now = time.monotonic()
        for old in [key for key, one in _questions.items() if now - one.asked_at > _KEPT]:
            del _questions[old]
        question = _questions.get(about)
        if question is not None:
            return _look(question)
        if sum(map(_waiting, _questions.values())) >= _AT_ONCE:
            return None
    # Reading the database and the candles is not done under a lock every thread shares.
    new = _Question(facts(), models(), now, [_Seat() for _ in range(needed)])
    with _lock:
        return _look(_questions.setdefault(about, new))
