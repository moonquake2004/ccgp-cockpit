#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PLIST_PATH="$HOME/Library/LaunchAgents/com.waterfly.ccgp.octbackfill.plist"
if [ -x "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3" ]; then
  PY_BIN="/Library/Frameworks/Python.framework/Versions/3.14/bin/python3"
else
  PY_BIN="$(command -v python3)"
fi

mkdir -p "$HOME/Library/LaunchAgents" "$PROJECT_DIR/data"

cat > "$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.waterfly.ccgp.octbackfill</string>
  <key>ProgramArguments</key>
  <array>
    <string>${PY_BIN}</string>
    <string>${PROJECT_DIR}/scripts/oct_pipeline.py</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${PROJECT_DIR}</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <dict>
    <key>SuccessfulExit</key>
    <false/>
  </dict>
  <key>StandardOutPath</key>
  <string>${PROJECT_DIR}/data/oct_pipeline.out.log</string>
  <key>StandardErrorPath</key>
  <string>${PROJECT_DIR}/data/oct_pipeline.err.log</string>
</dict>
</plist>
EOF

launchctl unload "$PLIST_PATH" 2>/dev/null || true
launchctl load "$PLIST_PATH"
echo "[OK] Installed persistent backfill launcher: $PLIST_PATH"
launchctl list | grep ccgp || true
