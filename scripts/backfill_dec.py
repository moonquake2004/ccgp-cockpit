#!/usr/bin/env python3
"""Polite stop-on-rate-limit backfill helper for CCGP Dec 1-16, 2026 Beijing central notices."""

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config


def fetch(url: str) -> str:
    cmd = [
        "curl", "-sS", "-L", "--max-time", "15",
        "-A", config.UA,
        "-H", "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "-H", "Accept-Language: zh-CN,zh;q=0.9",
        "-H", "Referer: http://www.ccgp.gov.cn/",
        url,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    return res.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2026:12:01")
    ap.add_argument("--end", default="2026:12:16")
    ap.add_argument("--max-pages", type=int, default=15)
    ap.add_argument("--sleep", type=float, default=8.0)
    args = ap.parse_args()

    slug_to_cat = {
        "gkzb": "公开招标", "zbgg": "中标公告", "cjgg": "成交公告", "gzgg": "更正公告",
        "xjgg": "询价公告", "jzxtpgg": "竞争性谈判", "dylygg": "单一来源", "zgysgg": "资格预审", "qtgg": "其他公告",
    }

    existing = {}
    if config.LIST_JSON.exists():
        for row in json.loads(config.LIST_JSON.read_text(encoding="utf-8")):
            existing[row["doc_id"]] = row

    added = 0
    for p in range(1, args.max_pages + 1):
        url = (
            f"http://search.ccgp.gov.cn/bxsearch?searchtype=1&page_index={p}&bidSort=1"
            f"&buyerName=&projectId=&pinMu=0&bidType=0&dbselect=bidx&kw="
            f"&start_time={args.start}&end_time={args.end}&timeType=6"
            f"&displayZone=%E5%8C%97%E4%BA%AC&zoneId=110000&pppStatus=0&agentName="
        )
        html = fetch(url)
        if not html or "频繁访问" in html:
            print(f"[STOP] Rate-limited or empty on page {p}. Try again later after cooldown.", flush=True)
            break
        links = re.findall(r'href="(http://www\.ccgp\.gov\.cn/cggg/zygg/([a-z]+)/(\d{6})/t(\d{8})_(\d+)\.htm)"[^>]*>(.*?)</a>', html, re.S)
        if not links:
            print(f"[DONE] No more links on page {p}.", flush=True)
            break
        for href, slug, ym, ymd, raw_id, raw_t in links:
            cat = slug_to_cat.get(slug, "其他公告")
            did = f"{cat}_{raw_id}"
            if did in existing:
                continue
            title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", raw_t)).strip()
            existing[did] = {
                "doc_id": did, "raw_id": raw_id, "category": cat, "title": title,
                "publish_date": f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}",
                "region": "北京市", "buyer": "", "url": href,
            }
            added += 1
        print(f"[BACKFILL] page {p}: found={len(links)}, total_added={added}", flush=True)
        time.sleep(args.sleep)

    if added > 0:
        result = sorted(existing.values(), key=lambda x: (x["publish_date"], x["doc_id"]), reverse=True)
        config.LIST_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[SAVED] Added {added} new items. Now run collect_ccgp.py --max-pages 0 --max-details 0 to download details.", flush=True)
    else:
        print("[INFO] 0 new items added.", flush=True)


if __name__ == "__main__":
    main()
