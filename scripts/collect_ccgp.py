#!/usr/bin/env python3
"""Polite single-threaded collector for CCGP static central announcement channels (HTTP)."""

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config


def fetch_html(url: str, referer: str = "http://www.ccgp.gov.cn/", retries: int = 2) -> str:
    for attempt in range(retries + 1):
        cmd = [
            "curl", "-sS", "-L", "--max-time", "15",
            "-A", config.UA,
            "-H", "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "-H", "Accept-Language: zh-CN,zh;q=0.9",
            "-H", f"Referer: {referer}",
            url,
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            if res.returncode == 0 and len(res.stdout) > 500:
                if "频繁访问" in res.stdout:
                    print(f"[WARN] Rate limited on {url}, sleeping 5s...", flush=True)
                    time.sleep(5)
                    continue
                return res.stdout
        except Exception:
            pass
        if attempt < retries:
            time.sleep(1.5 * (attempt + 1))
    return ""


def parse_list_items(html: str, cat_name: str, channel_path: str) -> list[dict]:
    items = []
    # Match <ul class="c_list_bid"> ... <li>...</li>
    m_ul = re.search(r'<ul[^>]*class="[^"]*c_list_bid[^"]*"[^>]*>(.*?)</ul>', html, re.S | re.I)
    block_html = m_ul.group(1) if m_ul else html
    for li in re.findall(r"<li[^>]*>(.*?)</li>", block_html, re.S | re.I):
        am = re.search(r'href="([^"]*t(\d{8})_(\d+)\.htm)"[^>]*title="([^"]*)"', li)
        if not am:
            am = re.search(r'href="([^"]*t(\d{8})_(\d+)\.htm)"[^>]*>(.*?)</a>', li, re.S)
        if not am:
            continue
        href, ymd, raw_id, raw_title = am.groups()
        title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", raw_title)).strip()
        if href.startswith("http"):
            url = href.replace("https://", "http://")
        elif href.startswith("./"):
            url = f"{config.BASE_URL}/{channel_path}/{href[2:]}"
        elif href.startswith("/"):
            url = f"{config.BASE_URL}{href}"
        else:
            url = f"{config.BASE_URL}/{channel_path}/{href}"

        plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", li)).strip()
        dm = re.search(r"发布时间[：:]\s*(\d{4}-\d{2}-\d{2})", plain)
        pub_date = dm.group(1) if dm else f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
        rm = re.search(r"地域[：:]\s*([^\s|]+)", plain)
        region = rm.group(1).strip() if rm else ""
        bm = re.search(r"采购人[：:]\s*(.+?)$", plain)
        buyer = bm.group(1).strip()[:60] if bm else ""

        items.append({
            "doc_id": f"{cat_name}_{raw_id}",
            "raw_id": raw_id,
            "category": cat_name,
            "title": title,
            "publish_date": pub_date,
            "region": region,
            "buyer": buyer,
            "url": url,
        })
    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-pages", type=int, default=5, help="Pages per channel (max 25)")
    ap.add_argument("--max-details", type=int, default=60, help="Max Beijing details to fetch in sample run")
    ap.add_argument("--region", default="北京", help="Region filter (empty for all)")
    ap.add_argument("--sleep", type=float, default=0.7)
    ap.add_argument("--url", action="append", default=[], help="Manually ingest one or more CCGP detail URLs")
    args = ap.parse_args()

    all_items: dict[str, dict] = {}
    if config.LIST_JSON.exists():
        try:
            for row in json.loads(config.LIST_JSON.read_text(encoding="utf-8")):
                all_items[row["doc_id"]] = row
        except Exception:
            pass

    if args.url:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        config.DETAIL_DIR.mkdir(parents=True, exist_ok=True)
        slug_to_cat = {
            "gkzb": "公开招标", "zbgg": "中标公告", "cjgg": "成交公告", "gzgg": "更正公告",
            "xjgg": "询价公告", "jzxtpgg": "竞争性谈判", "dylygg": "单一来源", "zgysgg": "资格预审", "qtgg": "其他公告",
        }
        for raw_url in args.url:
            u = raw_url.strip().replace("https://", "http://")
            mm = re.search(r"/(gkzb|zbgg|cjgg|gzgg)/\d+/t(\d{8})_(\d+)\.htm", u)
            if not mm:
                print(f"[WARN] Unrecognized URL pattern: {u}", flush=True)
                continue
            slug, ymd, raw_id = mm.groups()
            cat = slug_to_cat.get(slug, "中标公告")
            did = f"{cat}_{raw_id}"
            dh = fetch_html(u)
            if not dh or len(dh) < 500:
                print(f"[ERR] Failed to download: {u}", flush=True)
                continue
            (config.DETAIL_DIR / f"{did}.html").write_text(dh, encoding="utf-8")
            tm = re.search(r"<title[^>]*>(.*?)</title>", dh, re.S | re.I)
            title = re.sub(r"\s+", " ", tm.group(1)).strip() if tm else did
            plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", dh))
            dm = re.search(r"公告时间\s*(\d{4})年(\d{2})月(\d{2})日", plain)
            pub_date = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}" if dm else f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:8]}"
            bm = re.search(r"采购单位\s*([^\s]{2,40})", plain)
            buyer = bm.group(1).strip() if bm else ""
            rm = re.search(r"行政区域\s*([^\s]{2,15})", plain)
            region = rm.group(1).strip() if rm else "北京市"
            all_items[did] = {
                "doc_id": did, "raw_id": raw_id, "category": cat, "title": title,
                "publish_date": pub_date, "region": region, "buyer": buyer, "url": u,
            }
            print(f"[MANUAL] Ingested {did}: {title} ({pub_date}, {region})", flush=True)
        result = sorted(all_items.values(), key=lambda x: (x["publish_date"], x["doc_id"]), reverse=True)
        config.LIST_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return

    for cat_name, ch_path in config.CHANNELS.items():
        for p in range(args.max_pages):
            suffix = "index.htm" if p == 0 else f"index_{p}.htm"
            url = f"{config.BASE_URL}/{ch_path}/{suffix}"
            html = fetch_html(url)
            if not html:
                print(f"[WARN] Empty page {url}", flush=True)
                continue
            rows = parse_list_items(html, cat_name, ch_path)
            kept = 0
            for r in rows:
                if not args.region or args.region in r["region"] or args.region in r["buyer"]:
                    all_items[r["doc_id"]] = r
                    kept += 1
            print(f"[LIST] {cat_name} p{p + 1}: parsed={len(rows)}, kept({args.region or '全部'})={kept}", flush=True)
            time.sleep(args.sleep)

    result = sorted(all_items.values(), key=lambda x: (x["publish_date"], x["doc_id"]), reverse=True)
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.LIST_JSON.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[DONE] List saved: {len(result)} filtered items -> {config.LIST_JSON}", flush=True)

    # Download sample detail HTMLs politely
    config.DETAIL_DIR.mkdir(parents=True, exist_ok=True)
    todo = [r for r in result if not (config.DETAIL_DIR / f"{r['doc_id']}.html").exists()]
    if args.max_details > 0:
        todo = todo[:args.max_details]
    print(f"[DETAIL] Downloading {len(todo)} sample details (polite sleep={args.sleep}s)...", flush=True)
    ok = 0
    fail = 0
    for idx, r in enumerate(todo, 1):
        dh = fetch_html(r["url"], referer=f"{config.BASE_URL}/cggg/zygg/")
        if dh and len(dh) > 500:
            (config.DETAIL_DIR / f"{r['doc_id']}.html").write_text(dh, encoding="utf-8")
            ok += 1
        else:
            fail += 1
        if idx % 15 == 0 or idx == len(todo):
            print(f"  details: {idx}/{len(todo)} (ok={ok}, fail={fail})", flush=True)
        time.sleep(args.sleep)
    print(f"[DONE] Sample details ok={ok}, fail={fail}", flush=True)


if __name__ == "__main__":
    main()
