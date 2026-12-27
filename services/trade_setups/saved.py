"""A trader's saved setups, with the starting ones saved the first time they are looked at."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from database import trade_setups_db as store
from services.trade_setups.settings import starting_setups


def setups_of(user_id: str, kind: str, now: datetime) -> list[dict[str, Any]]:
    """The trader's setups of one kind, oldest first."""
    found = store.list_setups(user_id, kind)
    if not found:
        for name, config in starting_setups(kind).items():
            store.save_setup(user_id, kind, name, config, now)
        found = store.list_setups(user_id, kind)
    return found
