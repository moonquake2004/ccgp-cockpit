#!/usr/bin/env bash
# Chains the Sep 2026 CCGP backfill right after the Oct 2026 pipeline finishes.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
if [ -x "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3" ]; then
  PY_BIN="/Library/Frameworks/Python.framework/Versions/3.14/bin/python3"
else
  PY_BIN="$(command -v python3)"
fi

# Wait for the Oct pipeline to write its completion marker.
while [ ! -f "$PROJECT_DIR/data/oct_pipeline.done" ]; do
  sleep 60
done

exec "$PY_BIN" "$PROJECT_DIR/scripts/oct_pipeline.py" \
  --start 2026:09:01 --end 2026:09:30 --label "Sep" \
  --log "$PROJECT_DIR/data/sep_pipeline.log" \
  --done-file "$PROJECT_DIR/data/sep_pipeline.done"
