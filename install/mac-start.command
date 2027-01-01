#!/bin/zsh -l
# Starts this copy of OpenAlgo unless it already runs. Opened at login by mac-start-at-login.sh.

cd "$(dirname "$0")/.." || exit 1

port=$(sed -n "s/^FLASK_PORT *= *['\"]*\([0-9]*\).*/\1/p" .env 2>/dev/null | tail -1)
if /usr/bin/nc -z 127.0.0.1 "${port:-5000}" 2>/dev/null; then
    echo "OpenAlgo is already running on port ${port:-5000}."
    exit 0
fi

# uv is installed here when it is not on the login shell's path.
path+=("$HOME/.local/bin" "$HOME/.cargo/bin" /opt/homebrew/bin /usr/local/bin)
exec uv run app.py
