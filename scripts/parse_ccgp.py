#!/usr/bin/env python3
"""Parse CCGP cached detail HTML files (公告概要 table + body) into SQLite."""

import json
import re
import sqlite3
import sys
from html import unescape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config


def clean_text(s: str) -> str:
    s = unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"[\s\u00a0\u3000]+", " ", s).strip()


def html_to_lines(html: str) -> str:
    h = re.sub(r"<script[^>]*>.*?</script>", " ", html, flags=re.S | re.I)
    h = re.sub(r"<style[^>]*>.*?</style>", " ", h, flags=re.S | re.I)
    h = re.sub(r"</?(?:p|div|tr|li|br|h[1-6]|td|th)[^>]*>", "\n", h, flags=re.I)
    h = unescape(re.sub(r"<[^>]+>", " ", h))
    return "\n".join(re.sub(r"[\s\u00a0\u3000]+", " ", ln).strip() for ln in h.splitlines() if ln.strip())


def parse_summary_table(html: str) -> dict[str, str]:
    kv = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.I):
        tds = [clean_text(td) for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
        if len(tds) == 2 and tds[0] and tds[1]:
            kv[tds[0].rstrip("：:")] = tds[1]
        elif len(tds) == 4:
            if tds[0] and tds[1]:
                kv[tds[0].rstrip("：:")] = tds[1]
            if tds[2] and tds[3]:
                kv[tds[2].rstrip("：:")] = tds[3]
    return kv


def parse_amount_wan(val_str: str) -> float | None:
    if not val_str:
        return None
    m = re.search(r"([\d,\.]+)\s*(亿元|万元|万|元)", val_str)
    if not m:
        return None
    try:
        v = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    u = m.group(2)
    if "亿" in u:
        return round(v * 10000, 4)
    if "万" in u:
        return round(v, 4)
    return round(v / 10000, 4)


def parse_experts(raw: str) -> list[str]:
    if not raw:
        return []
    raw = re.sub(r"[（(][^）)]{1,20}[）)]", "", raw)
    parts = re.split(r"[、，,；;\s/]+", raw)
    out = []
    for p in parts:
        n = p.strip()
        if re.match(r"^[\u4e00-\u9fa5]{2,4}$", n) and n not in ("评审专家", "名单", "详见附件"):
            if n not in out:
                out.append(n)
    return out[:15]


def main():
    items = json.loads(config.LIST_JSON.read_text(encoding="utf-8"))
    rows = []
    with_detail = 0

    for it in items:
        dp = config.DETAIL_DIR / f"{it['doc_id']}.html"
        project_code = ""
        pinmu = ""
        region = it.get("region") or ""
        buyer = it.get("buyer") or ""
        agent = ""
        winner = ""
        budget_wan = None
        win_wan = None
        agency_fee_wan = None
        open_time = ""
        experts = []
        has_detail = 0

        if dp.exists() and dp.stat().st_size > 500:
            has_detail = 1
            with_detail += 1
            dh = dp.read_text(encoding="utf-8", errors="ignore")
            kv = parse_summary_table(dh)
            text = html_to_lines(dh)

            pinmu = kv.get("品目", "")
            region = kv.get("行政区域") or region
            buyer = kv.get("采购单位") or buyer
            agent = kv.get("代理机构名称") or ""

            # Amounts from summary table first, then body fallback
            budget_wan = parse_amount_wan(kv.get("预算金额", ""))
            if budget_wan is None:
                mb = re.search(r"预算金额[：:\s]*(?:人民币|￥)?\s*([\d,\.]+\s*(?:亿元|万元|万|元))", text)
                if mb:
                    budget_wan = parse_amount_wan(mb.group(1))

            win_wan = parse_amount_wan(kv.get("总中标金额", "") or kv.get("中标金额", "") or kv.get("总成交金额", ""))
            if win_wan is None:
                mw_amt = re.search(r"(?:总中标金额|总成交金额|中标[（(]成交[）)]金额|成交金额)[：:\s]*(?:人民币|￥)?\s*([\d,\.]+\s*(?:亿元|万元|万|元))", text)
                if mw_amt:
                    win_wan = parse_amount_wan(mw_amt.group(1))

            mfee = re.search(r"(?:代理费总金额|代理服务费)[：:\s]*(?:人民币|￥)?\s*([\d,\.]+\s*(?:亿元|万元|万|元))", text)
            if mfee:
                agency_fee_wan = parse_amount_wan(mfee.group(1))

            mp = re.search(r"(?:项目编号|采购项目编号)[：:]\s*([A-Za-z0-9\-/]+)", text)
            if mp:
                project_code = mp.group(1).strip()

            raw_ot = (
                kv.get("开标时间", "")
                or kv.get("开启时间", "")
                or kv.get("响应文件开启时间", "")
                or kv.get("提交响应文件截止时间", "")
                or kv.get("提交资格预审申请文件截止时间", "")
                or kv.get("截止时间", "")
                or kv.get("资格预审日期", "")
            )
            if not raw_ot:
                mo = re.search(
                    r"(?:开标时间|开启时间|提交响应文件截止时间|响应文件提交截止时间|截止时间|资格预审日期)[：:\s]*(\d{4}[-年]\d{1,2}[-月]\d{1,2}日?\s*\d{1,2}[:：时点]\d{2})",
                    text,
                )
                if not mo:
                    mo = re.search(
                        r"于\s*(\d{4}[-年]\d{1,2}[-月]\d{1,2}日?\s*\d{1,2}[:：时点]\d{2})",
                        text,
                    )
                if mo:
                    raw_ot = mo.group(1)
            if raw_ot:
                nm = re.search(r"(\d{4})[-年](\d{1,2})[-月](\d{1,2})日?\s*(\d{1,2})[:：时点](\d{2})", raw_ot)
                if nm:
                    open_time = f"{nm.group(1)}-{int(nm.group(2)):02d}-{int(nm.group(3)):02d} {int(nm.group(4)):02d}:{nm.group(5)}"
                else:
                    nd = re.search(r"(\d{4})[-年](\d{1,2})[-月](\d{1,2})", raw_ot)
                    if nd:
                        open_time = f"{nd.group(1)}-{int(nd.group(2)):02d}-{int(nd.group(3)):02d}"

            mw_org = re.search(r"(?:中标[（(]?成交[）)]?|中标|成交)?供应商名称[：:]\s*([^\n]{2,60})", text)
            if mw_org:
                winner = re.split(r"\s+(?:供应商地址|地址|中标|成交|金额)", mw_org.group(1))[0].strip()

            exp_raw = kv.get("评审专家名单", "")
            if not exp_raw:
                me = re.search(r"评审专家[（(]?[^）)\n]*[）)]?\s*名单[：:]\s*([^\n]{2,300})", text)
                if me:
                    exp_raw = me.group(1)
            experts = parse_experts(exp_raw)

        rows.append({
            "doc_id": it["doc_id"],
            "category": it["category"],
            "title": it["title"],
            "publish_date": it["publish_date"],
            "region": region,
            "project_code": project_code,
            "pinmu": pinmu,
            "buyer": buyer,
            "agent": agent,
            "winner": winner,
            "budget_wan": budget_wan,
            "win_wan": win_wan,
            "agency_fee_wan": agency_fee_wan,
            "open_time": open_time,
            "experts_json": json.dumps(experts, ensure_ascii=False),
            "expert_count": len(experts),
            "url": it["url"],
            "has_detail": has_detail,
        })

    conn = sqlite3.connect(config.DB_PATH)
    cur = conn.cursor()
    cur.execute("DROP TABLE IF EXISTS notices")
    cur.execute("""
        CREATE TABLE notices (
            doc_id TEXT PRIMARY KEY,
            category TEXT,
            title TEXT,
            publish_date TEXT,
            region TEXT,
            project_code TEXT,
            pinmu TEXT,
            buyer TEXT,
            agent TEXT,
            winner TEXT,
            budget_wan REAL,
            win_wan REAL,
            agency_fee_wan REAL,
            open_time TEXT,
            experts_json TEXT,
            expert_count INTEGER,
            url TEXT,
            has_detail INTEGER
        )
    """)
    cols = list(rows[0].keys())
    cur.executemany(
        f"INSERT INTO notices ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
        [[r[c] for c in cols] for r in rows],
    )
    conn.commit()

    print(f"[DB] Built {config.DB_PATH}: total={len(rows)} (with_detail={with_detail})")
    for cat, cnt in cur.execute("SELECT category, COUNT(*) FROM notices GROUP BY category"):
        print(f"  {cat}: {cnt}")
    print("  With project_code:", cur.execute("SELECT COUNT(*) FROM notices WHERE project_code!=''").fetchone()[0])
    print("  With pinmu:", cur.execute("SELECT COUNT(*) FROM notices WHERE pinmu!=''").fetchone()[0])
    print("  With budget_wan:", cur.execute("SELECT COUNT(*) FROM notices WHERE budget_wan IS NOT NULL").fetchone()[0])
    print("  With win_wan:", cur.execute("SELECT COUNT(*) FROM notices WHERE win_wan IS NOT NULL").fetchone()[0])
    print("  With winner:", cur.execute("SELECT COUNT(*) FROM notices WHERE winner!=''").fetchone()[0])
    print("  With experts:", cur.execute("SELECT COUNT(*) FROM notices WHERE expert_count > 0").fetchone()[0])
    print("  With agency_fee:", cur.execute("SELECT COUNT(*) FROM notices WHERE agency_fee_wan IS NOT NULL").fetchone()[0])
    print("  Date range:", cur.execute("SELECT MIN(publish_date), MAX(publish_date) FROM notices").fetchone())
    conn.close()


if __name__ == "__main__":
    main()
