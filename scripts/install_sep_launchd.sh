#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PLIST_PATH="$HOME/Library/LaunchAgents/com.waterfly.ccgp.sepbackfill.plist"

mkdir -p "$HOME/Library/LaunchAgents" "$PROJECT_DIR/data"
chmod +x "$PROJECT_DIR/scripts/sep_chain.sh"

cat > "$PLIST_PATH" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.waterfly.ccgp.sepbackfill</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>${PROJECT_DIR}/scripts/sep_chain.sh</string>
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
  <string>${PROJECT_DIR}/data/sep_pipeline.out.log</string>
  <key>StandardErrorPath</key>
  <string>${PROJECT_DIR}/data/sep_pipeline.err.log</string>
</dict>
</plist>
EOF

launchctl unload "$PLIST_PATH" 2>/dev/null || true
launchctl load "$PLIST_PATH"
echo "[OK] Installed Sep backfill chain launcher: $PLIST_PATH"
launchctl list | grep ccgp || true
