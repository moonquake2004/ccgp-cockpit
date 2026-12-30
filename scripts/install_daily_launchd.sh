#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/Users/waterfly/DoubaoWork/chats/2026-12-30/new-chat-1/ccgp"
PLIST_PATH="$HOME/Library/LaunchAgents/com.waterfly.ccgp.daily.plist"
PY_BIN="$(command -v python3)"

mkdir -p "$HOME/Library/LaunchAgents" "$PROJECT_DIR/data"

cat > "$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.waterfly.ccgp.daily</string>
  <key>ProgramArguments</key>
  <array>
    <string>${PY_BIN}</string>
    <string>${PROJECT_DIR}/scripts/auto_update.py</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${PROJECT_DIR}</string>
  <key>StartCalendarInterval</key>
  <array>
    <dict>
      <key>Hour</key>
      <integer>9</integer>
      <key>Minute</key>
      <integer>10</integer>
    </dict>
    <dict>
      <key>Hour</key>
      <integer>20</integer>
      <key>Minute</key>
      <integer>10</integer>
    </dict>
  </array>
  <key>StandardOutPath</key>
  <string>${PROJECT_DIR}/data/auto_update.log</string>
  <key>StandardErrorPath</key>
  <string>${PROJECT_DIR}/data/auto_update.err.log</string>
  <key>RunAtLoad</key>
  <false/>
</dict>
</plist>
EOF

launchctl unload "$PLIST_PATH" 2>/dev/null || true
launchctl load "$PLIST_PATH"
echo "[OK] Installed daily 09:10 launchd agent: $PLIST_PATH"
launchctl list | grep ccgp || true
