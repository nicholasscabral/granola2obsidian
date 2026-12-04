#!/bin/sh
# Stops and removes the launchd agent. Notes, state and logs are left alone.
set -eu
LABEL="com.$(id -un).granola2obsidian"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
launchctl unload "$PLIST" 2>/dev/null || true
rm -f "$PLIST"
echo "Removed $LABEL."
