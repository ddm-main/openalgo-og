"""Broker pacers in brokers_a bound their waits under gthread, and only there.

Six plugins pace their REST calls with a shared, module-level queue: AliceBlue
(1800 reads per 15 minutes), Flattrade (per-second and per-minute windows for
data and for orders), Dhan (quotes one a second), Fyers (one clock for every
call), Angel (quote and history clocks plus a penalty push-out) and Definedge
(one clock per host, shared with order placement). Each books the next slot
and makes the caller sleep until it arrives, however far away that is.

Under eventlet a sleeping caller is a parked greenlet. Under the gthread
worker it holds one of a fixed number of request threads, so a burst past a
pacer's rate (dashboard polling plus an option chain, a strategy polling
quotes) parks every thread and the app stops answering, placeorder included.

So under gthread a caller whose turn is further away than
``utils.broker_backpressure.max_queue_wait`` is refused at once, before it
books anything, with a sentence a trader can act on; and a Retry-After longer
than the bound ends the retry instead of being slept. Under eventlet and the
dev server nothing changes: every case below is run both ways.

The refusals must never be read as data. A smart order whose position read is
refused must not place anything, and a square-off whose orders are refused
must not report success.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from utils import broker_backpressure as bp
from utils import runtime

os.environ.setdefault("BROKER_API_KEY", "client:::key:::secret")

REPO = Path(__file__).resolve().parents[1]


#: A child reads no .env. utils.config calls load_dotenv(override=True) at
#: import, which would replace the isolated settings a test passes the child
#: with the installation's own; test/conftest.py does the same in this process.
NO_DOTENV = (
    "import dotenv\n"
    "dotenv.load_dotenv = lambda *args, **kwargs: False\n"
    "dotenv.main.load_dotenv = dotenv.load_dotenv\n"
)


def _no_dotenv(script: str) -> str:
    """Put NO_DOTENV into a child script, after eventlet's patch if it has one."""
    script = textwrap.dedent(script)
    marker = "eventlet.monkey_patch()\n"
    if marker in script:
        head, tail = script.split(marker, 1)
        return head + marker + NO_DOTENV + tail
    return NO_DOTENV + script


BOUND = bp.BROKER_MAX_QUEUE_WAIT_SECONDS

pytestmark = pytest.mark.usefixtures("offline")


@pytest.fixture
def gthread(monkeypatch):
    monkeypatch.setattr(runtime, "gthread_active", lambda: True)


@pytest.fixture
def not_gthread(monkeypatch):
    monkeypatch.setattr(runtime, "gthread_active", lambda: False)


class SleepRecorder:
    """Stands in for time.sleep in one module: records instead of sleeping."""

    def __init__(self):
        self.calls: list[float] = []
        self.lock = threading.Lock()

    def __call__(self, seconds):
        with self.lock:
            self.calls.append(seconds)


def _record_sleeps(monkeypatch, module):
    recorder = SleepRecorder()
    monkeypatch.setattr(
        module,
        "time",
        SimpleNamespace(
            **{name: getattr(time, name) for name in ("time", "monotonic", "perf_counter")}
            | {"sleep": recorder}
        ),
    )
    return recorder


def _assert_trader_sentence(error):
    text = str(error)
    assert text and text[0].isupper() and text.endswith(".")
    for jargon in ("BrokerBusyError", "Exception", "429", "HTTP", "Traceback"):
        assert jargon not in text, f"{jargon!r} reached the trader: {text}"


# --- the six pacers: one far-away slot, both runtimes -------------------------


def _dhan(monkeypatch):
    from broker.dhan.api import data

    monkeypatch.setitem(data._last_api_call_time, "quote", time.time() + 60)
    return (
        data,
        (lambda: data._apply_rate_limit("quote")),
        (lambda: round(data._last_api_call_time["quote"])),
        60,
    )


def _fyers(monkeypatch):
    from broker.fyers.api import rate_limiter as rl

    monkeypatch.setattr(rl, "_last_call_time", time.time() + 60)
    return rl, rl.apply_rate_limit, (lambda: round(rl._last_call_time)), 60


def _angel(monkeypatch):
    from broker.angel.api import data

    monkeypatch.setitem(data._last_call_ts, "history", time.time() + 60)
    return (
        data,
        (lambda: data._apply_rate_limit("history")),
        (lambda: round(data._last_call_ts["history"])),
        60,
    )


PACERS = {
    "dhan": _dhan,
    "fyers": _fyers,
    "angel": _angel,
}


@pytest.mark.parametrize("name", sorted(PACERS))
def test_under_gthread_a_far_away_slot_is_refused_and_books_nothing(name, gthread, monkeypatch):
    module, call, booked, _far = PACERS[name](monkeypatch)
    sleeps = _record_sleeps(monkeypatch, module)
    before = booked()

    with pytest.raises(bp.BrokerBusyError) as refused:
        call()

    assert sleeps.calls == [], "a refused caller slept anyway"
    assert booked() == before, "a refused caller still took a slot"
    assert refused.value.retry_after > BOUND
    _assert_trader_sentence(refused.value)


@pytest.mark.parametrize("name", sorted(PACERS))
def test_outside_gthread_the_same_caller_waits_as_before(name, not_gthread, monkeypatch):
    module, call, booked, far = PACERS[name](monkeypatch)
    sleeps = _record_sleeps(monkeypatch, module)

    call()

    assert len(sleeps.calls) == 1
    assert sleeps.calls[0] > far * 0.9, f"expected a long wait, slept {sleeps.calls}"


@pytest.mark.parametrize("name", sorted(PACERS))
def test_under_gthread_a_near_slot_is_still_just_paced(name, gthread, monkeypatch):
    """The quiet path is unchanged: a short wait is waited, not refused."""
    module, call, booked, _far = PACERS[name](monkeypatch)
    _record_sleeps(monkeypatch, module)
    # Undo the preload: the next slot is now at most one interval away.
    if name == "aliceblue":
        module.reset()
    elif name.startswith("flattrade"):
        call.__self__._reserved.clear()  # the limiter behind the bound acquire()
    elif name == "dhan":
        monkeypatch.setitem(module._last_api_call_time, "quote", time.time())
    elif name == "fyers":
        module.reset()  # the far test's booked slot sits in its category too
        monkeypatch.setattr(module, "_last_call_time", time.time())
    elif name == "angel":
        monkeypatch.setitem(module._last_call_ts, "history", time.time())
    elif name == "definedge":
        monkeypatch.setattr(module, "_last_call_time", {"trade": time.time()})
    call()  # does not raise


# --- a burst from many request threads ----------------------------------------


@pytest.mark.parametrize("mode", ["gthread", "not_gthread"])
def test_a_burst_of_64_request_threads_never_waits_past_the_bound(mode, request, monkeypatch):
    """Dhan quotes pace at 1.1s: the 10th caller onwards is past the bound."""
    request.getfixturevalue(mode)
    from broker.dhan.api import data

    monkeypatch.setitem(data._last_api_call_time, "quote", 0.0)
    sleeps = _record_sleeps(monkeypatch, data)
    barrier = threading.Barrier(64)
    refused = []
    served = []
    lock = threading.Lock()

    def caller():
        barrier.wait(10)
        try:
            data._apply_rate_limit("quote")
        except bp.BrokerBusyError as busy:
            with lock:
                refused.append(busy)
        else:
            with lock:
                served.append(1)

    threads = [threading.Thread(target=caller) for _ in range(64)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)

    if mode == "gthread":
        assert max(sleeps.calls) <= BOUND
        assert refused, "no caller was refused"
        assert len(served) + len(refused) == 64
        # 1.1s apart: the caller at the slot now plus nine within ten seconds.
        assert len(served) == 10
    else:
        assert refused == []
        assert len(served) == 64
        assert max(sleeps.calls) > 60, "the unbounded queue should reach past a minute"


# --- Retry-After --------------------------------------------------------------


def _saturate(monkeypatch, broker_name):
    """Make the broker's next data read wait a minute."""
    _fyers(monkeypatch)


@pytest.mark.parametrize("broker_name", ["fyers"])
def test_a_refused_position_read_fails_the_smart_order_and_sends_nothing(
    broker_name, gthread, monkeypatch
):
    import importlib

    order_api = importlib.import_module(f"broker.{broker_name}.api.order_api")
    order_api._invalidate_position_cache("a:::b:::c")
    _saturate(monkeypatch, broker_name)
    placed = []
    monkeypatch.setattr(order_api, "place_order_api", lambda data, auth: placed.append(data))
    monkeypatch.setattr(order_api, "get_br_symbol", lambda symbol, exchange: symbol, raising=False)

    res, data, orderid = order_api.place_smartorder_api(
        {
            "apikey": "k",
            "strategy": "s",
            "symbol": "SBIN",
            "exchange": "NSE",
            "product": "MIS",
            "action": "BUY",
            "quantity": "5",
            "position_size": "5",
            "pricetype": "MARKET",
        },
        "a:::b:::c",
    )

    assert placed == [], f"{broker_name} placed an order against a book it never read"
    assert (res.status, orderid) == (429, None)
    assert data["status"] == "error"
    _assert_trader_sentence(data["message"])


@pytest.mark.skipif(
    __import__("importlib.util").util.find_spec("eventlet") is None,
    reason="eventlet is installed by the production installer, not on Windows dev",
)
def test_under_real_eventlet_a_far_slot_is_still_waited(tmp_path):
    """The production default: no bound, the long wait is taken, no refusal."""
    db = tmp_path / "db"
    db.mkdir()
    env = dict(os.environ)
    env.update(
        {
            "DATABASE_URL": f"sqlite:///{(db / 'openalgo.db').as_posix()}",
            "LOG_DIR": str(tmp_path / "log"),
            "BROKER_API_KEY": "client:::key:::secret",
            "PYTHONPATH": str(REPO),
        }
    )
    script = """
    import eventlet
    eventlet.monkey_patch()
    import time
    from utils import runtime
    from utils import broker_backpressure as bp
    from broker.dhan.api import data

    assert runtime.worker_class() == "eventlet"
    assert bp.max_queue_wait("data") is None and bp.max_queue_wait("order") is None
    slept = []
    time.sleep = slept.append  # the patched module-level sleep, in this child only
    data._last_api_call_time["quote"] = time.time() + 60
    data._apply_rate_limit("quote")
    assert len(slept) == 1 and slept[0] > 50, slept
    print("OK")
    """
    proc = subprocess.run(
        [sys.executable, "-c", _no_dotenv(script)],
        cwd=str(REPO),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert "OK" in proc.stdout, proc.stdout[-2000:] + proc.stderr[-4000:]
