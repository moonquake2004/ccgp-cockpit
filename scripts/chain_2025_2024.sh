#!/usr/bin/env bash
# Sequentially backfill 2025 full year then 2024 full year (Dec -> Jan within each year),
# skipping months whose pipeline already finished. The CCGP search index retains 2024+ only.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
if [ -x "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3" ]; then
  PY_BIN="/Library/Frameworks/Python.framework/Versions/3.14/bin/python3"
else
  PY_BIN="$(command -v python3)"
fi

SPECS=(
  "2025:12:01|2025:12:31|Dec25"
  "2025:11:01|2025:11:30|Nov25"
  "2025:10:01|2025:10:31|Oct25"
  "2025:09:01|2025:09:30|Sep25"
  "2025:08:01|2025:08:31|Aug25"
  "2025:07:01|2025:07:31|Jul25"
  "2025:06:01|2025:06:30|Jun25"
  "2025:05:01|2025:05:31|May25"
  "2025:04:01|2025:04:30|Apr25"
  "2025:03:01|2025:03:31|Mar25"
  "2025:02:01|2025:02:28|Feb25"
  "2025:01:01|2025:01:31|Jan25"
  "2024:12:01|2024:12:31|Dec24"
  "2024:11:01|2024:11:30|Nov24"
  "2024:10:01|2024:10:31|Oct24"
  "2024:09:01|2024:09:30|Sep24"
  "2024:08:01|2024:08:31|Aug24"
  "2024:07:01|2024:07:31|Jul24"
  "2024:06:01|2024:06:30|Jun24"
  "2024:05:01|2024:05:31|May24"
  "2024:04:01|2024:04:30|Apr24"
  "2024:03:01|2024:03:31|Mar24"
  "2024:02:01|2024:02:29|Feb24"
  "2024:01:01|2024:01:31|Jan24"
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
echo "[CHAIN] all configured 2025/2024 months complete"
