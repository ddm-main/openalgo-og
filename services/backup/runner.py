"""Start backups from the running app, one at a time, and once a day by itself."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from services.backup.archive import (
    AUTOMATIC,
    IST,
    KEEP_AUTOMATIC,
    BackupError,
    backup_folder,
    list_backups,
)
from utils.logging import get_logger
from utils.shutdown import register_shutdown_hook

logger = get_logger(__name__)

ROOT = Path(__file__).resolve().parents[2]
EVERY = timedelta(hours=24)
#: How often the day-old check runs. Short, because a laptop sleeps through a fixed hour.
CHECK_EVERY_S = 900.0
FIRST_CHECK_S = 120.0
TIMEOUT_S = 1800.0
FAILED = "The backup could not be made. The OpenAlgo log has the details; try again."


@dataclass
class _State:
    running: bool = False
    error: str | None = None


_state = _State()
_lock = threading.Lock()
_stop = threading.Event()
_started = threading.Event()


def _run_worker(kind: str) -> dict[str, Any]:
    # A file, not a pipe: nothing here reads while the worker runs.
    with tempfile.TemporaryFile("w+") as out:
        process = subprocess.Popen(
            [sys.executable, "-m", "services.backup.worker", kind],
            cwd=ROOT,
            stdout=out,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + TIMEOUT_S
        try:
            while process.poll() is None:
                if _stop.is_set() or time.monotonic() > deadline:
                    raise BackupError("The backup was stopped before it finished.")
                time.sleep(0.2)
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
        out.seek(0)
        text = out.read()
    try:
        answer = json.loads(text.strip().splitlines()[-1])
    except (IndexError, ValueError):
        answer = None
    if not isinstance(answer, dict):
        logger.error("The backup process failed: %s", text[-4000:])
        raise BackupError(FAILED)
    return answer


def _back_up(kind: str) -> None:
    """Run one claimed backup and release the claim."""
    error: str | None = FAILED
    try:
        answer = _run_worker(kind)
        error = answer.get("error")
        if error is None:
            logger.info("Backup made: %s", answer["name"])
        else:
            logger.error("Backup not made: %s", error)
    except BackupError as refused:
        error = str(refused)
        logger.exception("Backup not made")
    except Exception:
        logger.exception("Backup not made")
    finally:
        with _lock:
            _state.running, _state.error = False, error


def _claim() -> bool:
    with _lock:
        if _state.running:
            return False
        _state.running, _state.error = True, None
        return True


def start_backup(kind: str) -> bool:
    """Start a backup in the background. False when one is already running."""
    if not _claim():
        return False
    try:
        threading.Thread(target=_back_up, args=(kind,), name="Backup", daemon=True).start()
    except RuntimeError:
        with _lock:
            _state.running, _state.error = False, FAILED
        raise
    return True


def status() -> dict[str, Any]:
    """What the Backups page shows."""
    with _lock:
        running, error = _state.running, _state.error
    folder = backup_folder(ROOT)
    return {
        "running": running,
        "error": error,
        "folder": str(folder),
        "keep_automatic": KEEP_AUTOMATIC,
        "backups": [
            {**item, "made_at": item["made_at"].isoformat()} for item in list_backups(folder)
        ],
    }


def is_due(now: datetime) -> bool:
    """Whether the newest automatic backup is a day old, or there is none."""
    made = [
        item["made_at"] for item in list_backups(backup_folder(ROOT)) if item["kind"] == AUTOMATIC
    ]
    return not made or now - made[0] >= EVERY


def _run_daily(wait: Callable[[float], bool]) -> None:
    delay = FIRST_CHECK_S
    while not wait(delay):
        delay = CHECK_EVERY_S
        try:
            if is_due(datetime.now(IST)) and _claim():
                _back_up(AUTOMATIC)
        except (BackupError, OSError):
            logger.exception("The daily backup could not be checked")


def start_daily() -> bool:
    """Start the daily backup for the life of the process. False when already started."""
    with _lock:
        if _started.is_set():
            return False
        _started.set()
    register_shutdown_hook(_stop.set, name="backup", budget_s=1.0)
    threading.Thread(target=_run_daily, args=(_stop.wait,), name="DailyBackup", daemon=True).start()
    return True
