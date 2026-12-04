#!/bin/sh
# Installs (or reinstalls) the launchd agent that runs the sync on a timer.
# Usage: ./install.sh [interval_seconds]   (default 1200 = 20 minutes)
set -eu
DIR=$(cd "$(dirname "$0")" && pwd)
INTERVAL=${1:-1200}
LABEL="com.$(id -un).granola2obsidian"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

[ -f "$DIR/.env" ] || { echo "Missing .env. Run: cp .env.example .env, then edit it."; exit 1; }
mkdir -p "$DIR/logs" "$HOME/Library/LaunchAgents"

launchctl unload "$PLIST" 2>/dev/null || true
sed -e "s|__LABEL__|$LABEL|g" -e "s|__DIR__|$DIR|g" -e "s|__INTERVAL__|$INTERVAL|g" \
  "$DIR/launchd.plist.template" > "$PLIST"
plutil -lint "$PLIST" >/dev/null
launchctl load "$PLIST"
echo "Installed $LABEL, running every ${INTERVAL}s."
echo "History: /usr/bin/python3 $DIR/granola2obsidian.py --history"
