#!/bin/bash
# Starts OpenAlgo in a Terminal window each time you log in to this Mac.
#
# Usage, from the OpenAlgo folder:
#   ./install/mac-start-at-login.sh on       Start it at every login
#   ./install/mac-start-at-login.sh off      Stop doing that
#   ./install/mac-start-at-login.sh status   Say whether it is on
#
# It opens Terminal rather than running hidden, because macOS lets a hidden
# program read nothing in Documents. Closing that window stops OpenAlgo.

set -euo pipefail

if [ "$(uname)" != "Darwin" ]; then
    echo "This is only for a Mac."
    exit 1
fi

FOLDER="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# One for each copy of OpenAlgo on this Mac.
NAME="in.openalgo.start.$(printf '%s' "$FOLDER" | shasum | cut -c1-8)"
AGENT="$HOME/Library/LaunchAgents/$NAME.plist"
STARTER="$FOLDER/install/mac-start.command"

escaped() {
    printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'
}

case "${1:-status}" in
on)
    mkdir -p "$HOME/Library/LaunchAgents"
    cat >"$AGENT" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$NAME</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/open</string>
        <string>-a</string>
        <string>Terminal</string>
        <string>$(escaped "$STARTER")</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
</dict>
</plist>
PLIST
    echo "On. OpenAlgo starts in a Terminal window from your next login to this Mac."
    ;;
off)
    rm -f "$AGENT"
    echo "Off. OpenAlgo no longer starts by itself."
    ;;
status)
    if [ -f "$AGENT" ]; then echo "On."; else echo "Off."; fi
    ;;
*)
    echo "Say on, off or status."
    exit 1
    ;;
esac
