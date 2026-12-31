#!/usr/bin/env bash
# Sequentially backfill the remaining 2026 months (Aug -> Jan), skipping completed ones.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
if [ -x "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3" ]; then
  PY_BIN="/Library/Frameworks/Python.framework/Versions/3.14/bin/python3"
else
  PY_BIN="$(command -v python3)"
fi

SPECS=(
  "2026:08:01|2026:08:31|Aug"
  "2026:07:01|2026:07:31|Jul"
  "2026:06:01|2026:06:30|Jun"
  "2026:05:01|2026:05:31|May"
  "2026:04:01|2026:04:30|Apr"
  "2026:03:01|2026:03:31|Mar"
  "2026:02:01|2026:02:28|Feb"
  "2026:01:01|2026:01:31|Jan"
)

for spec in "${SPECS[@]}"; do
  IFS='|' read -r start end label <<< "$spec"
  slug=$(printf '%s' "$label" | tr '[:upper:]' '[:lower:]')
  done_file="$PROJECT_DIR/data/${slug}_pipeline.done"
  if [ -f "$done_file" ]; then
    echo "[SKIP] $label already done ($done_file)"
    continue
  fi
  echo "===== [CHAIN] $label $start .. $end ====="
  "$PY_BIN" "$PROJECT_DIR/scripts/oct_pipeline.py" \
    --start "$start" --end "$end" --label "$label" \
    --log "$PROJECT_DIR/data/${slug}_pipeline.log" \
    --done-file "$done_file"
done
echo "[CHAIN] all configured months complete"
