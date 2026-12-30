#!/usr/bin/env python3
"""End-to-end Oct 2026 CCGP backfill pipeline: list -> details -> DB -> cockpit -> commit/push."""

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
    py = sys.executable
    log("===== Oct backfill pipeline start =====")

    rc = run("backfill_range", [py, str(SCRIPTS / "backfill_range.py"), "--start", "2026:10:01", "--end", "2026:10:29", "--sleep", "10"])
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
        msg = f"chore: complete Oct 2026 CCGP backfill ({total} total)"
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

    (DATA / "oct_pipeline.done").write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
    log("===== Oct backfill pipeline complete =====")


if __name__ == "__main__":
    main()
