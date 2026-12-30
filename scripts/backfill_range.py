#!/usr/bin/env python3
"""Persistent polite range backfill for CCGP Beijing central notices.

Walks day by day over [--start, --end], paginates the search.ccgp.gov.cn bxsearch
result list, merges unseen notices into data/list_index.json (saved after each
day), and sleeps through rate-limit/WAF blocks instead of giving up. A small
state file records completed days so a restarted process resumes cleanly.

Usage:
    python3 scripts/backfill_range.py --start 2026:10:01 --end 2026:10:29
"""

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config

SLUG_TO_CAT = {
    "gkzb": "公开招标", "zbgg": "中标公告", "cjgg": "成交公告", "gzgg": "更正公告",
    "xjgg": "询价公告", "jzxtpgg": "竞争性谈判", "dylygg": "单一来源", "zgysgg": "资格预审", "qtgg": "其他公告",
}

LINK_RE = re.compile(
    r'href="(http://www\.ccgp\.gov\.cn/cggg/zygg/([a-z]+)/(\d{6})/t(\d{8})_(\d+)\.htm)"[^>]*>(.*?)</a>',
    re.S,
)
LINK_RE_LOOSE = re.compile(
    r'href="(?:https?:)?//?www\.ccgp\.gov\.cn/cggg/zygg/([a-z]+)/(\d{6})/t(\d{8})_(\d+)\.htm"[^>]*>(.*?)</a>',
    re.S,
)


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
        "-H", "Referer: http://www.ccgp.gov.cn/",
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


def parse_links(html: str) -> list[dict]:
    rows = []
    for m in LINK_RE.finditer(html):
        href, slug, ym, ymd, raw_id, raw_t = m.groups()
        rows.append((href, slug, ym, ymd, raw_id, raw_t))
    if not rows:
        for m in LINK_RE_LOOSE.finditer(html):
            slug, ym, ymd, raw_id, raw_t = m.groups()
            href = f"http://www.ccgp.gov.cn/cggg/zygg/{slug}/{ym}/t{ymd}_{raw_id}.htm"
            rows.append((href, slug, ym, ymd, raw_id, raw_t))
    out = []
    for href, slug, ym, ymd, raw_id, raw_t in rows:
        cat = SLUG_TO_CAT.get(slug, "其他公告")
        title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", raw_t)).strip()
        out.append({
            "doc_id": f"{cat}_{raw_id}",
            "raw_id": raw_id,
            "category": cat,
            "title": title,
            "publish_date": f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}",
            "region": "北京市",
            "buyer": "",
            "url": href.replace("https://", "http://"),
        })
    return out


def build_url(day: str, page: int) -> str:
    return (
        f"http://search.ccgp.gov.cn/bxsearch?searchtype=1&page_index={page}&bidSort=1"
        f"&buyerName=&projectId=&pinMu=0&bidType=0&dbselect=bidx&kw="
        f"&start_time={day}&end_time={day}&timeType=6"
        f"&displayZone=%E5%8C%97%E4%BA%AC&zoneId=110000&pppStatus=0&agentName="
    )


def quiet_window_now() -> str | None:
    """Return a label if we are inside the daily auto_update windows (09:07-09:22 / 20:07-20:22)."""
    now = datetime.now()
    hm = now.hour * 60 + now.minute
    if 9 * 60 + 7 <= hm < 9 * 60 + 22:
        return "morning auto-update window"
    if 20 * 60 + 7 <= hm < 20 * 60 + 22:
        return "evening auto-update window"
    return None


def sleep_until_quiet(log_path: Path, label: str) -> None:
    while True:
        w = quiet_window_now()
        if not w:
            return
        log(f"[PAUSE] {label}: waiting through {w}", log_path)
        time.sleep(60)


def save_list(existing: dict[str, dict], log_path: Path, day: str, added: int) -> int:
    # Re-read the file on disk and merge before writing so concurrent daily
    # collector updates are not lost.
    disk: dict[str, dict] = {}
    if config.LIST_JSON.exists():
        try:
            for row in json.loads(config.LIST_JSON.read_text(encoding="utf-8")):
                disk[row["doc_id"]] = row
        except Exception:
            pass
    for k, v in existing.items():
        disk.setdefault(k, v)
    result = sorted(disk.values(), key=lambda x: (x["publish_date"], x["doc_id"]), reverse=True)
    tmp = config.LIST_JSON.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(config.LIST_JSON)
    log(f"[SAVED] {day}: +{added} -> total {len(result)}", log_path)
    return len(result)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026:10:01")
    ap.add_argument("--end", default="2026:10:29")
    ap.add_argument("--sleep", type=float, default=10.0, help="Pause between normal page requests")
    ap.add_argument("--max-pages-per-day", type=int, default=60)
    ap.add_argument("--cooldown", type=float, default=600.0, help="Initial cooldown seconds on block")
    ap.add_argument("--max-cooldown", type=float, default=1800.0)
    ap.add_argument("--log", default=str(config.DATA_DIR / "backfill_range.log"))
    ap.add_argument("--state", default=str(config.DATA_DIR / "backfill_range_state.json"))
    args = ap.parse_args()

    log_path = Path(args.log)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    state_path = Path(args.state)
    state = {"done_days": {}}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            state.setdefault("done_days", {})
        except Exception:
            pass

    existing: dict[str, dict] = {}
    if config.LIST_JSON.exists():
        for row in json.loads(config.LIST_JSON.read_text(encoding="utf-8")):
            existing[row["doc_id"]] = row

    start = datetime.strptime(args.start, "%Y:%m:%d")
    end = datetime.strptime(args.end, "%Y:%m:%d")
    days = []
    d = start
    while d <= end:
        days.append(d.strftime("%Y:%m:%d"))
        d += timedelta(days=1)

    log(f"[START] range {args.start}..{args.end} days={len(days)} already_done={len(state['done_days'])} total={len(existing)}", log_path)

    cooldown = args.cooldown
    total_added = 0
    for day in days:
        if day in state["done_days"]:
            continue
        day_added = 0
        page = 1
        prev_ids: set[str] = set()
        while page <= args.max_pages_per_day:
            sleep_until_quiet(log_path, day)
            html, code = fetch(build_url(day, page))
            if is_blocked(html, code):
                log(f"[BLOCK] {day} p{page} http={code} size={len(html)} -> cooldown {int(cooldown)}s", log_path)
                time.sleep(cooldown)
                cooldown = min(cooldown * 1.5, args.max_cooldown)
                continue
            cooldown = args.cooldown
            rows = parse_links(html)
            if not rows:
                log(f"[DONE-DAY] {day}: no links on p{page}, day_added={day_added}", log_path)
                break
            ids = {r["doc_id"] for r in rows}
            if ids <= prev_ids:
                log(f"[DONE-DAY] {day}: p{page} repeats an earlier page, day_added={day_added}", log_path)
                break
            prev_ids |= ids
            new = 0
            for r in rows:
                if r["doc_id"] not in existing:
                    existing[r["doc_id"]] = r
                    new += 1
            day_added += new
            total_added += new
            log(f"[PAGE] {day} p{page}: links={len(rows)} new={new} day_added={day_added}", log_path)
            if page > 1 and new == 0:
                # Pure repeats (some sites echo page 1 when page_index overflows).
                log(f"[DONE-DAY] {day}: p{page} had no new ids, day_added={day_added}", log_path)
                break
            page += 1
            time.sleep(args.sleep)

        if page > args.max_pages_per_day:
            log(f"[WARN] {day}: hit max_pages_per_day={args.max_pages_per_day}, day_added={day_added}", log_path)

        if day_added > 0:
            save_list(existing, log_path, day, day_added)
            # reflect any concurrent disk additions in our in-memory map
            for row in json.loads(config.LIST_JSON.read_text(encoding="utf-8")):
                existing.setdefault(row["doc_id"], row)
        else:
            log(f"[DAY-DONE] {day}: no new items", log_path)

        state["done_days"][day] = day_added
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    log(f"[ALL-DONE] added={total_added} total={len(existing)}", log_path)
    (config.DATA_DIR / "backfill_range.done").write_text(
        datetime.now().isoformat(timespec="seconds"), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
