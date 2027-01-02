#!/usr/bin/env python3
"""End-to-end CCGP backfill pipeline: list -> details -> DB -> cockpit -> commit/push.

Defaults to the Oct 2026 range; pass --start/--end/--label for other months.
"""

import argparse
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
DATA = ROOT / "data"
LOG = DATA / "oct_pipeline.log"
sys.path.insert(0, str(ROOT))
import config


def log(msg: str) -> None:
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(name: str, cmd: list[str], cwd: Path = ROOT) -> int:
    log(f">>> {name}: {' '.join(cmd)}")
    res = subprocess.run(cmd, cwd=str(cwd))
    log(f"<<< {name} rc={res.returncode}")
    return res.returncode


def wait_quiet_windows() -> None:
    while True:
        now = datetime.now()
        hm = now.hour * 60 + now.minute
        if 9 * 60 + 5 <= hm < 9 * 60 + 25 or 20 * 60 + 5 <= hm < 20 * 60 + 25:
            log("[PAUSE] waiting through daily auto-update window")
            time.sleep(60)
            continue
        return


def total_count() -> int:
    con = sqlite3.connect(str(config.DB_PATH))
    try:
        return con.execute("select count(*) from notices").fetchone()[0]
    finally:
        con.close()


def main():
    global LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026:10:01")
    ap.add_argument("--end", default="2026:10:29")
    ap.add_argument("--label", default="Oct")
    ap.add_argument("--log", default=str(DATA / "oct_pipeline.log"))
    ap.add_argument("--done-file", default=str(DATA / "oct_pipeline.done"))
    args = ap.parse_args()
    LOG = Path(args.log)

    py = sys.executable
    log(f"===== {args.label} backfill pipeline start =====")

    rc = run("backfill_range", [py, str(SCRIPTS / "backfill_range.py"), "--start", args.start, "--end", args.end, "--sleep", "10"])
    if rc != 0:
        log("[ERR] backfill_range failed; abort")
        sys.exit(1)

    rc = run("download_missing", [py, str(SCRIPTS / "download_missing.py"), "--sleep", "0.5"])
    if rc != 0:
        log("[ERR] download_missing failed; abort")
        sys.exit(1)

    wait_quiet_windows()
    rc = run("parse_ccgp", [py, str(SCRIPTS / "parse_ccgp.py")])
    if rc != 0:
        log("[ERR] parse_ccgp failed; abort")
        sys.exit(1)

    rc = run("generate_dashboard", [py, str(SCRIPTS / "generate_dashboard.py")])
    if rc != 0:
        log("[ERR] generate_dashboard failed; abort")
        sys.exit(1)

    shutil.copyfile(ROOT / "outputs" / "ccgp_cockpit.html", ROOT / "docs" / "index.html")
    log("[SYNC] docs/index.html updated from outputs/ccgp_cockpit.html")

    total = total_count()
    log(f"[DB] total notices = {total}")

    # Commit & push
    subprocess.run(["git", "add", "data/list_index.json", "outputs/ccgp_cockpit.html", "docs/index.html",
                    "scripts/backfill_range.py", "scripts/download_missing.py", "scripts/oct_pipeline.py"], cwd=str(ROOT))
    staged = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=str(ROOT)).returncode
    if staged != 0:
        msg = f"chore: complete {args.label} {args.start[:4]} CCGP backfill ({total} total)"
        r = subprocess.run(["git", "-c", "user.name=waterfly",
                            "-c", "user.email=waterfly@waterflydeMacBook-Air-2.local",
                            "commit", "-m", msg], cwd=str(ROOT))
        if r.returncode != 0:
            log("[ERR] git commit failed")
            sys.exit(1)
        log(f"[GIT] committed: {msg}")
    else:
        log("[GIT] nothing new to commit")

    pushed = False
    for attempt in range(1, 4):
        r = subprocess.run(["git", "push", "origin", "main"], cwd=str(ROOT), capture_output=True, text=True, timeout=180)
        if r.returncode == 0:
            pushed = True
            log("[GIT] pushed to origin/main")
            break
        log(f"[WARN] git push attempt {attempt} failed: {r.stderr.strip()[:200]}")
        time.sleep(60 * attempt)
    if not pushed:
        log("[ERR] git push failed after retries")
        sys.exit(1)

    Path(args.done_file).write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
    log(f"===== {args.label} backfill pipeline complete =====")


if __name__ == "__main__":
    main()
