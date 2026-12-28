"""Stops a Mac from going to sleep by itself while OpenAlgo has work to do at a set time.

macOS sleeps an idle computer, and a sleeping computer runs no scan and closes
no trade. ``caffeinate``, which every Mac has, holds that off while it runs. A
closed lid still sleeps the computer. Elsewhere this does nothing, because a
server does not sleep.
"""

from __future__ import annotations

import os
import subprocess
import sys

from utils import real_threading
from utils.logging import get_logger

logger = get_logger(__name__)

_PROGRAM = "/usr/bin/caffeinate"
_STOP_WAIT_S = 2

_lock = real_threading.Lock()
_running: subprocess.Popen[bytes] | None = None


def hold(wanted: bool) -> None:
    """Keep the computer awake from now on, or let it sleep again. Safe to call every minute."""
    global _running
    if sys.platform != "darwin":
        return
    ended = None
    with _lock:
        # poll() also clears away one that ended by itself.
        alive = _running is not None and _running.poll() is None
        if wanted and not alive:
            # -i holds off idle sleep, on battery too; -w ends it with this process, however it ends.
            _running = subprocess.Popen(
                [_PROGRAM, "-i", "-w", str(os.getpid())],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            logger.info("Keeping this Mac awake while there is work to do")
        elif not wanted:
            ended, _running = (_running if alive else None), None
    if ended is not None:
        _end(ended)
        logger.info("This Mac may sleep again")


def _end(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        process.wait(timeout=_STOP_WAIT_S)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


__all__ = ["hold"]
