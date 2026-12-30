#!/usr/bin/env python3
"""Download missing CCGP detail HTML files (polite, persistent through rate limits)."""

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config


def log(msg: str, log_path: Path) -> None:
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    with log_path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def fetch(url: str) -> tuple[str, int]:
    cmd = [
        "curl", "-sS", "-L", "--max-time", "20", "-w", "\n__HTTP_CODE__:%{http_code}",
        "-A", config.UA,
        "-H", "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "-H", "Accept-Language: zh-CN,zh;q=0.9",
        "-H", "Referer: http://www.ccgp.gov.cn/cggg/zygg/",
        url,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        out = res.stdout or ""
    except Exception:
        return "", 0
    code = 0
    m = re.search(r"\n__HTTP_CODE__:(\d+)\s*$", out)
    if m:
        code = int(m.group(1))
        out = out[: m.start()]
    return out, code


def is_blocked(html: str, code: int) -> bool:
    if code in (403, 429, 503):
        return True
    if not html or len(html) < 500:
        return True
    if "频繁访问" in html or "您无法继续访问" in html or "请求被阻断" in html:
        return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sleep", type=float, default=0.5)
    ap.add_argument("--cooldown", type=float, default=300.0)
    ap.add_argument("--max-cooldown", type=float, default=1800.0)
    ap.add_argument("--log", default=str(config.DATA_DIR / "download_missing.log"))
    args = ap.parse_args()

    log_path = Path(args.log)
    config.DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    cooldown = args.cooldown

    rounds = 0
    while True:
        rounds += 1
        rows = json.loads(config.LIST_JSON.read_text(encoding="utf-8"))
        todo = [
            r for r in rows
            if not (config.DETAIL_DIR / f"{r['doc_id']}.html").exists()
            or (config.DETAIL_DIR / f"{r['doc_id']}.html").stat().st_size <= 500
        ]
        log(f"[ROUND {rounds}] list={len(rows)} missing={len(todo)}", log_path)
        if not todo:
            log("[ALL-DONE] no missing detail files", log_path)
            return
        ok = 0
        fail = 0
        for idx, r in enumerate(todo, 1):
            url = r["url"]
            while True:
                html, code = fetch(url)
                if is_blocked(html, code):
                    fail += 1
                    log(f"[BLOCK] {r['doc_id']} http={code} size={len(html)} -> cooldown {int(cooldown)}s", log_path)
                    time.sleep(cooldown)
                    cooldown = min(cooldown * 1.5, args.max_cooldown)
                    continue
                cooldown = args.cooldown
                break
            (config.DETAIL_DIR / f"{r['doc_id']}.html").write_text(html, encoding="utf-8")
            ok += 1
            if idx % 50 == 0 or idx == len(todo):
                log(f"[DETAIL] {idx}/{len(todo)} ok={ok} blocked_retries={fail}", log_path)
            time.sleep(args.sleep)
        # loop again to verify nothing is left (list may have grown meanwhile)


if __name__ == "__main__":
    main()
