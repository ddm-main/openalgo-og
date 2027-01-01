"""The AI check: asked before a trade, able only to agree, halve or refuse it."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from desk_world import SBIN, USER, World, plain, start, trades, words
from test_by_hand import ORDERS, body
from test_kinds import CALL, option_setup, option_signal, options  # noqa: F401 - a fixture
from test_routes import client  # noqa: F401 - `client` is a fixture

from database import agent_db, stock_filter_db
from database import trade_desk_db as store
from services.agent import builder
from services.risk import Side
from services.stock_filter import scan
from services.trade_desk import ai_check, desk, settings, watching
from services.trade_desk.ai_check import Opinion
from services.trade_desk.market import Price
from services.trade_setups.manage import Levels

NIFTY = ("NIFTY", "NSE_INDEX")
GOOD = '{"answer": "take", "reason": "The candles agree."}'


class Models:
    """The trader's AI models. Each replies as told, or stays silent until ``answer``."""

    def __init__(self) -> None:
        self.replies: dict[int, str | Exception | None] = {1: GOOD}
        self.asked: list[tuple[int, str]] = []
        self.silent = threading.Event()
        #: What a silent model says once it may speak.
        self.late: str | None = None
        self.threads: list[Any] = []

    def call(self, model_id: int, prompt: str) -> Opinion | None:
        self.asked.append((model_id, prompt))
        reply = self.replies[model_id]
        if reply is None:
            self.silent.wait(30)
            return None if self.late is None else ai_check.read(self.late, "late")
        if isinstance(reply, Exception):
            raise reply
        return ai_check.read(reply, f"AI {model_id}")


@pytest.fixture
def ai(world: World, monkeypatch: pytest.MonkeyPatch) -> Iterator[Models]:
    made = Models()
    monkeypatch.setattr(ai_check, "_call", made.call)
    monkeypatch.setattr(ai_check, "models", lambda: sorted(made.replies))
    monkeypatch.setattr(ai_check, "can_ask", lambda needed=1: len(made.replies) >= needed)
    monkeypatch.setattr(stock_filter_db, "fundamentals_of", lambda _symbol: None)
    real = ai_check.real_threading.Thread

    def thread(**values: Any) -> Any:
        made.threads.append(real(**values))
        return made.threads[-1]

    monkeypatch.setattr(ai_check.real_threading, "Thread", thread)
    ai_check._questions.clear()
    yield made
    made.silent.set()
    for each in made.threads:
        each.join(30)
    ai_check._questions.clear()


def switched_on(world: World, setup: dict[str, Any] | None = None, **more: Any) -> int:
    run_id = start(world, setup or plain(), **more)
    store.save_settings(USER, {**store.get_settings(USER), "ai_check": True})
    world.step()
    return run_id


def step(world: World, ai: Models, times: int = 1) -> None:
    """Let what was asked be answered, then run a pass."""
    for _ in range(times):
        for each in ai.threads:
            each.join(30)
        world.step()


def opinions() -> list[tuple[Any, ...]]:
    rows = store.db_session.query(store.DeskOpinion).order_by(store.DeskOpinion.id)
    return [(row.answer, row.quantity, row.reason, row.model) for row in rows]


def test_a_trade_waits_for_the_answer_and_is_then_placed(world: World, ai: Models) -> None:
    run_id = switched_on(world)
    world.signal(run_id, Side.BUY, 100)
    world.step()
    assert world.sent() == []
    step(world, ai)
    assert world.sent() == [("BUY", 100)]
    assert len(ai.asked) == 1
    assert opinions() == [("take", 100, "The candles agree.", "AI 1")]
    assert "AI check agreed for SBIN: The candles agree. (AI 1)" in words()


def test_nothing_is_asked_while_it_is_off(world: World, ai: Models) -> None:
    run_id = start(world, plain())
    world.step()
    world.signal(run_id, Side.BUY, 100)
    world.step()
    assert (world.sent(), ai.asked) == ([("BUY", 100)], [])


def test_a_trade_the_ai_is_against_is_not_placed(world: World, ai: Models) -> None:
    ai.replies[1] = '{"answer": "skip", "reason": "It is late."}'
    run_id = switched_on(world)
    world.signal(run_id, Side.BUY, 100)
    world.step()
    step(world, ai, 2)
    assert (world.sent(), len(ai.asked)) == ([], 1)
    assert "Buy signal in SBIN not traded: the AI check was against it: It is late. (AI 1)" in (
        words()
    )
    assert opinions() == [("skip", 100, "It is late.", "AI 1")]


@pytest.mark.parametrize(("shares", "sent"), [(100, [("BUY", 50)]), (3, [("BUY", 1)]), (1, [])])
def test_a_smaller_trade_is_half_and_never_none(
    world: World, ai: Models, shares: int, sent: list[tuple[str, int]]
) -> None:
    ai.replies[1] = '{"answer": "smaller", "reason": "Mixed."}'
    setup = plain()
    setup["quantity"]["shares"] = shares
    run_id = switched_on(world, setup)
    world.signal(run_id, Side.BUY, 100)
    world.step()
    step(world, ai)
    assert world.sent() == sent
    assert any("this is already the smallest" in line for line in words()) is (not sent)


@pytest.mark.parametrize(("lots", "sent"), [(3, [("BUY", 75)]), (1, [])])
def test_a_smaller_option_trade_stays_in_whole_lots(
    options: World,  # noqa: F811
    ai: Models,
    lots: int,
    sent: list[tuple[str, int]],
) -> None:
    ai.replies[1] = '{"answer": "smaller", "reason": "Mixed."}'
    setup = option_setup()
    setup["quantity"]["lots"] = lots
    run_id = switched_on(options, setup, kind="option")
    option_signal(options, run_id)
    step(options, ai)
    assert options.sent() == sent
    assert f"Entry, a price of {CALL[0]}: 150.00" in ai.asked[0][1]
    assert "Signal: BUY NIFTY at 25010.00" in ai.asked[0][1]


def test_the_price_is_judged_again_when_the_answer_comes(world: World, ai: Models) -> None:
    setup = plain()
    setup["entry"]["most_late_pct"] = 0.5
    run_id = switched_on(world, setup)
    world.signal(run_id, Side.BUY, 100)
    world.step()
    world.price(103)
    step(world, ai)
    assert world.sent() == []
    assert any("run too far" in line for line in words())


def test_the_next_ai_is_asked_when_one_fails_or_makes_no_sense(world: World, ai: Models) -> None:
    ai.replies = {1: ConnectionError("no"), 2: "Buy it!", 3: GOOD}
    run_id = switched_on(world)
    world.signal(run_id, Side.BUY, 100)
    world.step()
    step(world, ai, 3)
    assert [model for model, _prompt in ai.asked] == [1, 2, 3]
    assert world.sent() == [("BUY", 100)]


def test_a_silent_ai_is_passed_over(
    world: World, ai: Models, monkeypatch: pytest.MonkeyPatch
) -> None:
    ai.replies = {1: None, 2: GOOD}
    run_id = switched_on(world)
    world.signal(run_id, Side.BUY, 100)
    world.step()
    world.step()
    assert [model for model, _prompt in ai.asked] == [1]
    monkeypatch.setattr(ai_check, "WAIT", 0)
    world.step()
    ai.threads[-1].join(30)
    world.step()
    assert world.sent() == [("BUY", 100)]


@pytest.mark.parametrize("replies", [{}, {1: "no idea"}])
def test_no_answer_is_no_trade(world: World, ai: Models, replies: dict[int, str]) -> None:
    ai.replies = dict(replies)
    run_id = switched_on(world)
    world.signal(run_id, Side.BUY, 100)
    world.step()
    step(world, ai, 2)
    assert world.sent() == []
    assert any("no AI answered the check" in line for line in words())
    assert [answer for answer, *_rest in opinions()] == ["none"]


def two(world: World, ai: Models, second: str | Exception) -> None:
    """A signal judged by two AIs, of which the first agrees."""
    ai.replies = {1: GOOD, 2: second}
    run_id = switched_on(world)
    store.save_settings(USER, {**store.get_settings(USER), "ai_two": True})
    world.signal(run_id, Side.BUY, 100)
    world.step()
    step(world, ai, 2)


def test_two_ais_that_agree_open_the_trade(world: World, ai: Models) -> None:
    two(world, ai, GOOD)
    assert sorted(model for model, _prompt in ai.asked) == [1, 2]
    assert world.sent() == [("BUY", 100)]
    assert opinions() == [("take", 100, "The candles agree.", "AI 1 and AI 2")]


@pytest.mark.parametrize(
    ("answer", "sent"), [("smaller", [("BUY", 50)]), ("skip", [])], ids=["smaller", "skip"]
)
def test_the_more_careful_of_two_ais_counts(
    world: World, ai: Models, answer: str, sent: list[tuple[str, int]]
) -> None:
    two(world, ai, f'{{"answer": "{answer}", "reason": "Weak."}}')
    assert world.sent() == sent
    assert opinions() == [(answer, 100, "Weak.", "AI 2")]


def test_one_answer_is_not_enough_when_two_are_needed(world: World, ai: Models) -> None:
    two(world, ai, ConnectionError("no"))
    assert world.sent() == []
    assert any("no AI answered the check" in line for line in words())


# --- Buying more of an open trade ---------------------------------------------------


def growing(world: World, ai: Models, reply: str | None) -> None:
    """A trade the AI agreed to has gained enough to buy 50 more, and the AI then replies so."""
    setup = plain()
    setup["exits"]["target"]["on"] = False
    setup["exits"]["add"]["on"] = True
    run_id = switched_on(world, setup)
    world.price(100)
    world.signal(run_id, Side.BUY, 100, score=64.0)
    world.step()
    step(world, ai, 2)
    assert world.sent() == [("BUY", 100)]
    ai.asked.clear()
    ai.replies[1] = reply
    assert trades()[0]["state"]["ai"] == "The candles agree. (AI 1)"
    assert trades()[0]["state"]["score"] == 64
    world.price(101)
    world.signal(run_id, None, 101, still_buy=True)
    world.step()
    assert world.sent() == [("BUY", 100)]


@pytest.mark.parametrize(
    ("answer", "more"),
    [("take", [("BUY", 50)]), ("smaller", [("BUY", 25)]), ("skip", [])],
)
def test_buying_more_asks_first(
    world: World, ai: Models, answer: str, more: list[tuple[str, int]]
) -> None:
    growing(world, ai, f'{{"answer": "{answer}", "reason": "Because."}}')
    step(world, ai, 2)
    assert world.sent()[1:] == more
    ((_model, prompt),) = ai.asked
    assert "BUY 50 more SBIN on NSE at 101.00" in prompt


def test_buying_more_is_given_up_when_the_ai_stays_silent(world: World, ai: Models) -> None:
    growing(world, ai, None)
    ai.late = GOOD
    world.step(301)
    ai.silent.set()
    step(world, ai, 2)
    assert (len(world.sent()), len(ai.asked)) == (1, 1)


def test_a_signal_too_old_by_the_time_of_the_answer_is_dropped(world: World, ai: Models) -> None:
    ai.replies = {1: None}
    run_id = switched_on(world)
    world.signal(run_id, Side.BUY, 100)
    world.step()
    world.step(301)
    assert world.sent() == []
    assert any("the AI check did not answer in time" in line for line in words())
    assert desk._waiting == {}


def test_an_open_trade_is_closed_while_an_ai_is_silent(world: World, ai: Models) -> None:
    run_id = switched_on(world)
    world.signal(run_id, Side.BUY, 100)
    world.step()
    step(world, ai)
    ai.replies = {1: None}
    world.price(200, ("INFY", "NSE"))
    world.signal(run_id, Side.BUY, 200, instrument=("INFY", "NSE"))
    world.price(98)
    world.step()
    assert world.sent() == [("BUY", 100), ("SELL", 100)]


def test_only_a_few_questions_are_out_at_once(world: World, ai: Models) -> None:
    ai.replies = {1: None}
    for number in range(5):
        assert ai_check.ask(number, lambda: "facts") is None
    assert len(ai.asked) <= 3
    assert len(ai.threads) == 3


def test_the_question_names_the_trade_and_nothing_about_the_trader(
    world: World, ai: Models, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = switched_on(world)
    world.prices[NIFTY] = Price(24750, None, None, 25000)
    world.prices[SBIN] = Price(100, 99.95, 100.05, 98)
    monkeypatch.setattr(stock_filter_db, "fundamentals_of", lambda _symbol: {"P/E": 12.5})
    world.signal(run_id, Side.SELL, 100, why="the averages crossed", score=72.0)
    world.step()
    step(world, ai)
    ((_model, prompt),) = ai.asked
    for fact in (
        "SELL 100 SBIN on NSE",
        "averages crossed",
        "Stop loss: 101.00",
        "Target: 98.00",
        "until 15:10 today",
        "Score of the signal, from 0 to 100: 72",
        "SBIN today: +2.04%",
        "NIFTY today: -1.00%",
        "Company figures: P/E 12.5",
        "% of what the target makes",
    ):
        assert fact in prompt
    assert "Setup 1" not in prompt
    assert "sandbox" not in prompt.lower()


@pytest.mark.parametrize(
    "text",
    [
        "",
        "take",
        '{"answer": "TAKE", "reason": "x"}',
        '{"answer": "take"}',
        '{"answer": "buy more"}',
    ]
    + ['{"answer": "take", "reason": " "}', '{"answer": ["take"], "reason": "x"}', "} {"],
)
def test_a_reply_that_is_not_an_answer_is_none(text: str) -> None:
    assert ai_check.read(text, "AI") is None


def test_an_answer_may_have_words_around_it() -> None:
    assert ai_check.read(f"Sure.\n```json\n{GOOD}\n```", "AI") == Opinion(
        "take", "The candles agree.", "AI"
    )


def test_starting_fresh_clears_the_sandbox_opinions_only(world: World, ai: Models) -> None:
    run_id = switched_on(world)
    world.signal(run_id, Side.BUY, 100)
    world.step()
    step(world, ai)
    (row,) = store.db_session.query(store.DeskOpinion).all()
    row_id = row.id
    store.add_opinion(
        {
            **{c.name: getattr(row, c.name) for c in row.__table__.columns},
            "id": None,
            "mode": "live",
        }
    )
    store.save_refusal_result(row_id, -5)
    store.start_round(USER, None, {}, world.now.replace(tzinfo=None), lambda: None)
    assert store.db_session.query(store.DeskOpinionResult).count() == 0
    assert [row.mode for row in store.db_session.query(store.DeskOpinion)] == ["live"]


# --- The switch, and orders placed by hand ------------------------------------------


@pytest.fixture
def by_hand_ready(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scan, "api_key_for", lambda _user: "key")
    monkeypatch.setattr(watching, "levels", lambda *_: Levels())


def test_it_can_be_switched_on_only_with_a_model(client, world, ai):  # noqa: F811
    ai.replies = {}
    asked = {**settings.START, "ai_check": True}
    refused = client.put("/trade-desk/api/settings", json=asked)
    assert refused.status_code == 400
    assert "Add an AI model" in refused.json["message"]
    assert settings.load(USER)["ai_check"] is False
    ai.replies = {1: GOOD}
    assert client.put("/trade-desk/api/settings", json=asked).status_code == 200
    # Another setting can still be saved after the last model was removed.
    ai.replies = {}
    assert client.put("/trade-desk/api/settings", json=asked).status_code == 200


def test_two_ais_need_two_models(client, world, ai):  # noqa: F811
    asked = {**settings.START, "ai_check": True}
    assert client.put("/trade-desk/api/settings", json=asked).status_code == 200
    refused = client.put("/trade-desk/api/settings", json={**asked, "ai_two": True})
    assert refused.status_code == 400
    assert "two AI models" in refused.json["message"]
    ai.replies[2] = GOOD
    assert client.put("/trade-desk/api/settings", json={**asked, "ai_two": True}).status_code == 200


def test_an_order_by_hand_shows_the_opinion_and_the_trader_decides(
    client,  # noqa: F811
    world,
    ai,
    by_hand_ready,
):
    ai.replies[1] = '{"answer": "skip", "reason": "It is late."}'
    run_id = switched_on(world)
    asked = body(run_id, stop_pct=1, quantity=10)
    seen = client.post(f"{ORDERS}/opinion", json=asked).json["data"]
    assert seen == {"state": "asking"}
    ai.threads[-1].join(30)
    seen = client.post(f"{ORDERS}/opinion", json=asked).json["data"]
    assert seen == {"state": "answered", "answer": "skip", "reason": "It is late.", "by": "AI 1"}
    assert client.post(ORDERS, json=asked).status_code == 202
    world.step()
    assert (world.sent(), len(ai.asked)) == ([("BUY", 10)], 1)


def test_no_opinion_is_offered_while_it_is_off(client, world, ai, by_hand_ready):  # noqa: F811
    run_id = start(world, plain())
    world.step()
    asked = body(run_id, stop_pct=1, quantity=10)
    assert client.post(f"{ORDERS}/opinion", json=asked).json["data"] == {"state": "off"}
    assert ai.asked == []


def test_an_engine_that_answers_only_in_a_chat_is_not_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [
        {"id": 5, "provider_kind": agent_db.ENGINE_PROVIDER_KIND},
        {"id": 7, "provider_kind": "x"},
    ]
    monkeypatch.setattr(agent_db, "list_models", lambda enabled_only: rows)
    assert ai_check.models() == [7]


def test_a_model_without_its_key_is_not_enough(monkeypatch: pytest.MonkeyPatch) -> None:
    usable = {7}

    def resolve(model_id: int) -> None:
        if model_id not in usable:
            raise builder.MissingCredential("No key.")

    monkeypatch.setattr(builder, "resolve_model", resolve)
    monkeypatch.setattr(ai_check, "models", lambda: [5, 7])
    assert ai_check.can_ask() is True
    assert ai_check.can_ask(2) is False
    usable.clear()
    assert ai_check.can_ask() is False


def test_two_threads_asking_about_one_trade_ask_the_ai_once(ai: Models) -> None:
    both = threading.Barrier(2)

    def facts() -> str:
        both.wait(30)
        return "facts"

    ask: Callable[[], object] = lambda: ai_check.ask("one", facts)  # noqa: E731
    askers = [threading.Thread(target=ask) for _ in range(2)]
    for each in askers:
        each.start()
    for each in askers:
        each.join(30)
    for each in ai.threads:
        each.join(30)
    assert len(ai.asked) == 1
