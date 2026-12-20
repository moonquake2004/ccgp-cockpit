#!/usr/bin/env python3
"""Daily incremental update for CCGP Beijing central ministries cockpit."""

import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def run_step(name: str, cmd: list[str]) -> bool:
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] >>> {name}", flush=True)
    res = subprocess.run(cmd, cwd=str(ROOT))
    if res.returncode != 0:
        print(f"[ERR] {name} failed ({res.returncode})", flush=True)
        return False
    return True


def main():
    py = sys.executable
    print(f"\n===== CCGP Beijing Central Auto Update ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')}) =====", flush=True)
    if not run_step("Collect CCGP Beijing (full 25 pages/channel)", [py, str(SCRIPTS / "collect_ccgp.py"), "--max-pages", "25", "--max-details", "0", "--region", "北京", "--sleep", "0.35"]):
        sys.exit(1)
    if not run_step("Parse & rebuild SQLite", [py, str(SCRIPTS / "parse_ccgp.py")]):
        sys.exit(1)
    if not run_step("Generate cockpit HTML", [py, str(SCRIPTS / "generate_dashboard.py")]):
        sys.exit(1)
    print(f"===== Done ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')}) =====\n", flush=True)


if __name__ == "__main__":
    main()
