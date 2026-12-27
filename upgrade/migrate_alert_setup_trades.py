#!/usr/bin/env python3
"""
Migration: the Stock and option strategies alert group on channels saved before it existed

Each trade a running strategy opens or closes is sent to the alert channels in the
"Stock and option strategies" group (setup_trades). A channel whose groups were saved before
this group existed would never receive one, so this script ticks the group once
on every saved channel that is on. The rules are those of
migrate_alert_openalgo_updates.py, whose code it uses.

This migration is idempotent - safe to run multiple times.

Usage:
    cd upgrade
    uv run migrate_alert_setup_trades.py           # Apply migration
    uv run migrate_alert_setup_trades.py --status  # Check status without changing anything
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import migrate_alert_openalgo_updates as groups  # noqa: E402 - needs the folder added above

GROUP = "setup_trades"
LABEL = "Stock and option strategies"

if __name__ == "__main__":
    sys.exit(groups.main(GROUP, LABEL))
