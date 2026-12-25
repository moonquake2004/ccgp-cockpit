#!/usr/bin/env python3
"""Generate standalone interactive CCGP Beijing Central Ministries Cockpit HTML."""

import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config

IT_KEYWORDS = (
    "信息化", "信息系统", "软件", "数据库", "网络安全", "信息安全", "等保", "密评",
    "服务器", "存储", "算力", "云计算", "政务云", "大数据", "人工智能", "物联网",
    "视频监控", "机房", "数据中心", "系统集成", "电子政务", "数字化", "智慧",
    "信创", "交换机", "防火墙", "光纤", "弱电", "通信", "计算机", "集群",
)


def parse_top_type(pinmu: str, title: str) -> str:
    first = (pinmu or "").split(",")[0].strip()
    if first.startswith("货物"):
        return "货物类"
    if first.startswith("服务"):
        return "服务类"
    if first.startswith("工程"):
        return "工程类"
    if re.search(r"(工程|施工|修缮|装修|改造)", title):
        return "工程类"
    if re.search(r"(服务|运维|咨询|租赁|物业|保安|保洁|检测)", title):
        return "服务类"
    return "货物类"


def parse_sub_pinmu(pinmu: str) -> str:
    if not pinmu:
        return "未分类"
    parts = [p.strip() for p in pinmu.split(",")[0].split("/") if p.strip()]
    if len(parts) >= 3:
        return parts[2]
    if len(parts) >= 2:
        return parts[1]
    return parts[0] if parts else "未分类"


def classify_sector(buyer: str) -> str:
    b = buyer or ""
    if re.search(r"(大学|学院|学校)", b):
        return "高校"
    if re.search(r"(科学院|研究院|研究所|实验室|工程院|社科院)", b):
        return "科研院所"
    if "医院" in b:
        return "医院"
    return "部委/机关/其他"


def is_rebid_title(title: str) -> int:
    t = title or ""
    if re.search(r"(二次装修|二次供水|二次加压)", t):
        return 0
    return 1 if re.search(r"(第二次|第三次|再次|重新招标|重新采购|二次招标|\(二次\)|（二次）)", t) else 0


def build_payload() -> dict:
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute("SELECT * FROM notices ORDER BY publish_date DESC, doc_id DESC")]
    conn.close()

    budget_by_code = {}
    for r in rows:
        code = (r.get("project_code") or "").strip()
        if code and r.get("budget_wan") and r["category"] == "公开招标":
            budget_by_code.setdefault(code, r["budget_wan"])

    for r in rows:
        r["top_type"] = parse_top_type(r.get("pinmu") or "", r.get("title") or "")
        r["sub_pinmu"] = parse_sub_pinmu(r.get("pinmu") or "")
        r["sector"] = classify_sector(r.get("buyer") or "")
        r["is_rebid"] = is_rebid_title(r.get("title") or "")
        r["is_it"] = 1 if any(k in f"{r.get('title','')} {r.get('pinmu','')}" for k in IT_KEYWORDS) else 0
        code = (r.get("project_code") or "").strip()
        if r["category"] in ("中标公告", "成交公告"):
            b = r.get("budget_wan") or budget_by_code.get(code)
            w = r.get("win_wan")
            r["matched_budget_wan"] = round(b, 2) if b else None
            r["saving_rate"] = round((b - w) / b * 100, 2) if (b and w and 0 < w <= b * 1.05) else None
        else:
            r["matched_budget_wan"] = round(r["budget_wan"], 2) if r.get("budget_wan") else None
            r["saving_rate"] = None

    cat_counts = Counter(r["category"] for r in rows)
    type_counts = Counter(r["top_type"] for r in rows)
    pinmu_cnt = Counter(r["sub_pinmu"] for r in rows if r["sub_pinmu"] != "未分类")
    pinmu_amt = defaultdict(float)
    for r in rows:
        if r["sub_pinmu"] != "未分类" and r.get("win_wan"):
            pinmu_amt[r["sub_pinmu"]] += r["win_wan"]

    top_pinmu = [
        {"name": k, "count": pinmu_cnt[k], "amount_wan": round(pinmu_amt[k], 2)}
        for k, _ in pinmu_cnt.most_common(12)
    ]

    # Daily trend
    day_map = defaultdict(lambda: {"公开招标": 0, "中标成交": 0, "更正公告": 0, "win_wan": 0.0})
    for r in rows:
        d = r.get("publish_date") or ""
        if not d:
            continue
        if r["category"] in ("中标公告", "成交公告"):
            day_map[d]["中标成交"] += 1
            if r.get("win_wan"):
                day_map[d]["win_wan"] += r["win_wan"]
        elif r["category"] == "公开招标":
            day_map[d]["公开招标"] += 1
        else:
            day_map[d]["更正公告"] += 1
    daily = [
        {"date": d, **v, "win_wan": round(v["win_wan"], 2)}
        for d, v in sorted(day_map.items())
    ]

    # Buyers
    b_cnt, b_amt = Counter(), defaultdict(float)
    for r in rows:
        b = (r.get("buyer") or "").strip()
        if not b:
            continue
        b_cnt[b] += 1
        amt = r.get("win_wan") if r["category"] in ("中标公告", "成交公告") else r.get("budget_wan")
        if amt:
            b_amt[b] += amt
    top_buyers = [
        {"name": k, "count": b_cnt[k], "amount_wan": round(b_amt[k], 2)}
        for k in sorted(b_cnt.keys(), key=lambda n: (-b_amt[n], -b_cnt[n]))[:15]
    ]

    # Winners & Company profiles
    w_cnt, w_amt = Counter(), defaultdict(float)
    w_it_cnt, w_it_amt = Counter(), defaultdict(float)
    comp_map = defaultdict(lambda: {"count": 0, "total_wan": 0.0, "buyers": Counter(), "pinmus": Counter(), "projects": []})
    for r in rows:
        if r["category"] not in ("中标公告", "成交公告"):
            continue
        w = (r.get("winner") or "").strip()
        if not w:
            continue
        w_cnt[w] += 1
        if r.get("win_wan"):
            w_amt[w] += r["win_wan"]
        if r["is_it"]:
            w_it_cnt[w] += 1
            if r.get("win_wan"):
                w_it_amt[w] += r["win_wan"]
        cm = comp_map[w]
        cm["count"] += 1
        if r.get("win_wan"):
            cm["total_wan"] += r["win_wan"]
        if r.get("buyer"):
            cm["buyers"][r["buyer"]] += 1
        if r.get("sub_pinmu") and r["sub_pinmu"] != "未分类":
            cm["pinmus"][r["sub_pinmu"]] += 1
        if len(cm["projects"]) < 20:
            cm["projects"].append({
                "title": r["title"], "date": r["publish_date"], "buyer": r["buyer"],
                "win": r.get("win_wan"), "pinmu": r["sub_pinmu"], "url": r["url"],
            })

    top_winners = [
        {"name": k, "count": w_cnt[k], "amount_wan": round(w_amt[k], 2)}
        for k in sorted(w_amt.keys(), key=lambda n: (-w_amt[n], -w_cnt[n]))[:15]
    ]
    top_it_winners = [
        {"name": k, "count": w_it_cnt[k], "amount_wan": round(w_it_amt[k], 2)}
        for k in sorted(w_it_amt.keys(), key=lambda n: (-w_it_amt[n], -w_it_cnt[n]))[:15]
    ]
    companies = {
        k: {
            "name": k, "count": v["count"], "total_wan": round(v["total_wan"], 2),
            "top_buyers": [x for x, _ in v["buyers"].most_common(5)],
            "top_pinmus": [x for x, _ in v["pinmus"].most_common(4)],
            "projects": v["projects"],
        }
        for k, v in comp_map.items()
    }

    # Agents & fee tiers
    a_cnt, a_fee, a_fee_cnt = Counter(), defaultdict(float), Counter()
    for r in rows:
        a = (r.get("agent") or "").strip()
        if not a:
            continue
        a_cnt[a] += 1
        if r.get("agency_fee_wan"):
            a_fee[a] += r["agency_fee_wan"]
            a_fee_cnt[a] += 1
    top_agents = [
        {
            "name": k, "count": a_cnt[k],
            "fee_total_wan": round(a_fee[k], 2),
            "fee_avg_wan": round(a_fee[k] / a_fee_cnt[k], 2) if a_fee_cnt[k] else 0,
        }
        for k, _ in a_cnt.most_common(15)
    ]

    tier_defs = [("<50万", 0, 50), ("50-100万", 50, 100), ("100-500万", 100, 500), ("500-1000万", 500, 1000), ("≥1000万", 1000, 1e9)]
    tier_data = {name: {"fees": [], "rates": []} for name, _, _ in tier_defs}
    for r in rows:
        w, f = r.get("win_wan"), r.get("agency_fee_wan")
        if w and f and w > 0 and f > 0:
            rate = f / w * 100
            if 0.05 <= rate <= 10:
                for name, lo, hi in tier_defs:
                    if lo <= w < hi:
                        tier_data[name]["fees"].append(f)
                        tier_data[name]["rates"].append(rate)
                        break
    fee_tiers = [
        {
            "tier": name, "count": len(tier_data[name]["rates"]),
            "avg_fee_wan": round(sum(tier_data[name]["fees"]) / len(tier_data[name]["fees"]), 2),
            "avg_rate_pct": round(sum(tier_data[name]["rates"]) / len(tier_data[name]["rates"]), 2),
        }
        for name, _, _ in tier_defs if tier_data[name]["rates"]
    ]

    # Experts & network
    exp_projs, exp_peers, exp_buyers, exp_win_it, exp_amt = defaultdict(list), defaultdict(Counter), defaultdict(Counter), defaultdict(Counter), defaultdict(float)
    for r in rows:
        exps = json.loads(r["experts_json"]) if r.get("experts_json") else []
        if not exps:
            continue
        b, w = (r.get("buyer") or "").strip(), (r.get("winner") or "").strip()
        for e in exps:
            exp_projs[e].append({
                "title": r["title"], "date": r["publish_date"], "buyer": b, "winner": w,
                "win_wan": r.get("win_wan"), "pinmu": r["sub_pinmu"], "url": r["url"],
            })
            if r.get("win_wan"):
                exp_amt[e] += r["win_wan"]
            if b:
                exp_buyers[e][b] += 1
            if w and r["is_it"]:
                exp_win_it[e][w] += 1
            for p in exps:
                if p != e:
                    exp_peers[e][p] += 1

    experts = sorted([
        {
            "name": e, "count": len(ps), "buyer_cnt": len(exp_buyers[e]),
            "amount_wan": round(exp_amt[e], 2),
            "top_peer": exp_peers[e].most_common(1)[0][0] if exp_peers[e] else "—",
            "top_peer_cnt": exp_peers[e].most_common(1)[0][1] if exp_peers[e] else 0,
            "projects": ps[:20],
        }
        for e, ps in exp_projs.items()
    ], key=lambda x: (-x["count"], -x["amount_wan"]))[:80]

    net_e = [x["name"] for x in experts[:16]]
    ne_set = set(net_e)
    bs, ws, be, ew, ee = Counter(), Counter(), Counter(), Counter(), Counter()
    for e in net_e:
        for b, c in exp_buyers[e].items():
            bs[b] += c; be[(b, e)] += c
        for w, c in exp_win_it[e].items():
            ws[w] += c; ew[(e, w)] += c
        for p, c in exp_peers[e].items():
            if p in ne_set and e < p:
                ee[(e, p)] += c
    nb = [k for k, _ in bs.most_common(10)]
    nw = [k for k, _ in ws.most_common(10)]
    network = {
        "buyers": [{"name": b, "count": bs[b]} for b in nb],
        "experts": [{"name": e, "count": len(exp_projs[e])} for e in net_e],
        "winners": [{"name": w, "count": ws[w]} for w in nw],
        "buyer_expert": [{"source": b, "target": e, "weight": c} for (b, e), c in be.items() if b in nb],
        "expert_winner": [{"source": e, "target": w, "weight": c} for (e, w), c in ew.items() if w in nw],
        "expert_peer": [{"source": a, "target": b, "weight": c} for (a, b), c in ee.items()][:30],
    }

    # Radar (公开招标 + 询价公告 + 竞争性谈判 + 资格预审)
    today = datetime.now().strftime("%Y-%m-%d")
    radar = [
        {
            "id": r["doc_id"], "cat": r["category"], "type": r["top_type"], "title": r["title"], "code": r.get("project_code") or "",
            "buyer": r.get("buyer") or "", "agent": r.get("agent") or "",
            "pinmu": r["sub_pinmu"], "budget": r.get("budget_wan"),
            "open": r.get("open_time") or "", "pub_date": r["publish_date"],
            "it": r["is_it"], "url": r["url"],
        }
        for r in rows if r["category"] in ("公开招标", "询价公告", "竞争性谈判", "资格预审")
    ]
    radar.sort(key=lambda x: (0 if (x["open"] and x["open"][:10] >= today) else (1 if x["open"] else 2), x["open"] or "9999", -(x["budget"] or 0)))

    # Risks & Failed bids (废标/终止/流标 + 更正/延期/变更)
    risks = []
    fail_buyer_cnt = Counter()
    for r in rows:
        t = r.get("title") or ""
        is_fail = 1 if re.search(r"(废标|终止|流标|取消|失败)", t) else 0
        is_corr = 1 if (r["category"] == "更正公告" or re.search(r"(更正|延期|变更)", t)) else 0
        if not is_fail and not is_corr:
            continue
        if is_fail and r.get("buyer"):
            fail_buyer_cnt[r["buyer"]] += 1
        risks.append({
            "cat": r["category"], "title": t, "buyer": r.get("buyer") or "",
            "sector": r["sector"], "pinmu": r["sub_pinmu"],
            "kind": "废标/终止/流标" if is_fail else "更正/延期/变更",
            "is_fail": is_fail,
            "date": r["publish_date"], "url": r["url"],
        })
    top_fail_buyers = [{"name": k, "count": v} for k, v in fail_buyer_cnt.most_common(12)]

    # Pricing benchmark by sub_pinmu (for 智能报价与对手)
    pinmu_bench_raw = defaultdict(lambda: {"wins": [], "budgets": [], "savings": [], "winners": Counter()})
    for r in rows:
        pm = r["sub_pinmu"]
        if pm == "未分类":
            continue
        if r.get("win_wan") and r["win_wan"] > 0:
            pinmu_bench_raw[pm]["wins"].append(r["win_wan"])
        if r.get("budget_wan") and r["budget_wan"] > 0:
            pinmu_bench_raw[pm]["budgets"].append(r["budget_wan"])
        if r.get("saving_rate") is not None and 0 <= r["saving_rate"] <= 60:
            pinmu_bench_raw[pm]["savings"].append(r["saving_rate"])
        if r.get("winner"):
            pinmu_bench_raw[pm]["winners"][r["winner"]] += 1
    pricing_bench = sorted([
        {
            "pinmu": pm,
            "win_cnt": len(v["wins"]),
            "avg_win": round(sum(v["wins"]) / len(v["wins"]), 2) if v["wins"] else 0,
            "med_win": round(sorted(v["wins"])[len(v["wins"]) // 2], 2) if v["wins"] else 0,
            "avg_saving": round(sum(v["savings"]) / len(v["savings"]), 1) if v["savings"] else None,
            "top_winner": v["winners"].most_common(1)[0][0] if v["winners"] else "—",
        }
        for pm, v in pinmu_bench_raw.items() if len(v["wins"]) >= 2
    ], key=lambda x: -x["win_cnt"])[:30]

    # Lifecycle (grouped by project_code)
    pgroups = defaultdict(list)
    for r in rows:
        code = (r.get("project_code") or "").strip()
        if code:
            pgroups[code].append(r)
    lifecycle = []
    for code, items in pgroups.items():
        items_s = sorted(items, key=lambda x: (x["publish_date"], x["doc_id"]))
        cats = {x["category"] for x in items_s}
        has_bid = any(c in cats for c in ("公开招标", "询价公告", "竞争性谈判", "资格预审"))
        has_corr = "更正公告" in cats
        has_win = any(c in cats for c in ("中标公告", "成交公告"))
        is_term = any(re.search(r"(废标|终止|流标|取消|失败)", x.get("title") or "") for x in items_s)
        if is_term:
            status = "已终止"
        elif has_win:
            status = "已中标"
        elif has_corr:
            status = "已更正"
        else:
            status = "招标中"
        budget = next((x["budget_wan"] for x in items_s if x.get("budget_wan")), None)
        win = next((x["win_wan"] for x in reversed(items_s) if x.get("win_wan")), None)
        savings = round((budget - win) / budget * 100, 2) if (budget and win and 0 < win <= budget * 1.05) else None
        lifecycle.append({
            "code": code,
            "title": items_s[0]["title"],
            "status": status,
            "ptype": items_s[0]["top_type"],
            "buyer": next((x["buyer"] for x in items_s if x.get("buyer")), ""),
            "winner": next((x["winner"] for x in reversed(items_s) if x.get("winner")), ""),
            "budget": round(budget, 2) if budget is not None else None,
            "win": round(win, 2) if win is not None else None,
            "savings": savings,
            "stages": len(cats),
            "notice_count": len(items_s),
            "has_bid": 1 if has_bid else 0,
            "has_corr": 1 if has_corr else 0,
            "has_win": 1 if has_win else 0,
            "it": 1 if any(x["is_it"] for x in items_s) else 0,
            "last_date": items_s[-1]["publish_date"],
            "events": [
                {
                    "cat": x["category"],
                    "title": x["title"],
                    "date": x["publish_date"],
                    "amt": round(x["win_wan"], 2) if x.get("win_wan") is not None else (round(x["budget_wan"], 2) if x.get("budget_wan") is not None else None),
                    "winner": x.get("winner") or "",
                    "open_dt": x.get("open_time") or "",
                    "url": x["url"],
                }
                for x in items_s
            ],
        })
    lifecycle.sort(key=lambda x: (-x["stages"], -x["notice_count"], "" if not x["last_date"] else "".join(chr(255 - ord(c)) for c in x["last_date"])))

    # Discount quartiles by ptype (matching zycg view-bidding)
    def pct_val(vals, q):
        if not vals:
            return None
        s = sorted(vals)
        idx = (len(s) - 1) * q
        lo = int(idx)
        hi = min(lo + 1, len(s) - 1)
        return round(s[lo] + (s[hi] - s[lo]) * (idx - lo), 2)

    disc_by_type = defaultdict(list)
    code_disc = {}
    for p in lifecycle:
        if p["budget"] and p["win"] and p["budget"] > 0 and 0.30 <= p["win"] / p["budget"] <= 1.05:
            d = round(p["win"] / p["budget"] * 100, 2)
            disc_by_type[p["ptype"]].append(d)
            disc_by_type["全部"].append(d)
            code_disc[p["code"]] = d
    discount_stats = {}
    for tp in ("货物类", "服务类", "工程类", "全部"):
        vals = disc_by_type.get(tp, [])
        discount_stats[tp] = {
            "n": len(vals),
            "p25": pct_val(vals, 0.25),
            "med": pct_val(vals, 0.50),
            "p75": pct_val(vals, 0.75),
            "avg": round(sum(vals) / len(vals), 2) if vals else None,
        }

    # Competitor profiles (top 300 by win count and total amount)
    comp_raw = defaultdict(lambda: {"types": Counter(), "count": 0, "total_wan": 0.0, "discs": []})
    for r in rows:
        w = (r.get("winner") or "").strip()
        if not w or r["category"] not in ("中标公告", "成交公告"):
            continue
        cr = comp_raw[w]
        cr["types"][r["top_type"]] += 1
        cr["count"] += 1
        if r.get("win_wan") and r["win_wan"] > 0:
            cr["total_wan"] += r["win_wan"]
        cd = code_disc.get((r.get("project_code") or "").strip())
        if cd is not None:
            cr["discs"].append(cd)
        elif r.get("budget_wan") and r.get("win_wan") and r["budget_wan"] > 0 and 0.30 <= r["win_wan"] / r["budget_wan"] <= 1.05:
            cr["discs"].append(round(r["win_wan"] / r["budget_wan"] * 100, 2))
    competitors = sorted([
        {
            "name": w,
            "main_type": v["types"].most_common(1)[0][0] if v["types"] else "其他",
            "count": v["count"],
            "total_wan": round(v["total_wan"], 2),
            "avg_disc": round(sum(v["discs"]) / len(v["discs"]), 1) if v["discs"] else None,
        }
        for w, v in comp_raw.items()
    ], key=lambda x: (-x["count"], -x["total_wan"]))[:300]

    # Buyer preferences & stickiness (projects >= 2)
    bpref_raw = defaultdict(lambda: {"proj": 0, "win": 0, "term": 0, "cycles": [], "discs": [], "winners": Counter()})
    for p in lifecycle:
        b = (p.get("buyer") or "").strip()
        if not b:
            continue
        bp = bpref_raw[b]
        bp["proj"] += 1
        if p["status"] == "已中标":
            bp["win"] += 1
        elif p["status"] == "已终止":
            bp["term"] += 1
        if p["winner"]:
            bp["winners"][p["winner"]] += 1
        if p["code"] in code_disc:
            bp["discs"].append(code_disc[p["code"]])
        bid_dates = [ev["date"] for ev in p["events"] if ev["cat"] in ("公开招标", "询价公告", "竞争性谈判", "资格预审") and ev.get("date")]
        win_dates = [ev["date"] for ev in p["events"] if ev["cat"] in ("中标公告", "成交公告") and ev.get("date")]
        if bid_dates and win_dates:
            try:
                d1 = datetime.strptime(bid_dates[0][:10], "%Y-%m-%d")
                d2 = datetime.strptime(win_dates[-1][:10], "%Y-%m-%d")
                diff = (d2 - d1).days
                if 0 <= diff <= 180:
                    bp["cycles"].append(diff)
            except Exception:
                pass
    buyer_prefs = sorted([
        {
            "name": b,
            "proj_cnt": v["proj"],
            "win_cnt": v["win"],
            "term_cnt": v["term"],
            "fail_rate": round(v["term"] / (v["win"] + v["term"]) * 100, 1) if (v["win"] + v["term"]) > 0 else 0.0,
            "avg_cycle": round(sum(v["cycles"]) / len(v["cycles"]), 1) if v["cycles"] else None,
            "avg_disc": round(sum(v["discs"]) / len(v["discs"]), 1) if v["discs"] else None,
            "top_winner": v["winners"].most_common(1)[0][0] if v["winners"] else "",
            "top_winner_cnt": v["winners"].most_common(1)[0][1] if v["winners"] else 0,
            "conc_pct": round(v["winners"].most_common(1)[0][1] / sum(v["winners"].values()) * 100, 1) if v["winners"] else 0.0,
        }
        for b, v in bpref_raw.items() if v["proj"] >= 2
    ], key=lambda x: (-x["proj_cnt"], -x["conc_pct"]))[:300]

    ledger = [
        {
            "id": r["doc_id"], "cat": r["category"], "title": r["title"], "date": r["publish_date"],
            "type": r["top_type"], "pinmu": r["sub_pinmu"], "code": r.get("project_code") or "",
            "buyer": r.get("buyer") or "", "agent": r.get("agent") or "", "winner": r.get("winner") or "",
            "budget": r.get("matched_budget_wan"), "win": r.get("win_wan"), "fee": r.get("agency_fee_wan"),
            "open": r.get("open_time") or "", "it": r["is_it"], "url": r["url"],
        }
        for r in rows
    ]

    dates = [r["publish_date"] for r in rows if r.get("publish_date")]
    total_win = round(sum(r["win_wan"] for r in rows if r.get("win_wan")), 2)

    # New intelligence modules
    sec_cnt = Counter(r["sector"] for r in rows)
    sec_amt = defaultdict(float)
    for r in rows:
        amt = r.get("win_wan") if r["category"] in ("中标公告", "成交公告") else r.get("budget_wan")
        if amt:
            sec_amt[r["sector"]] += amt
    sectors = [
        {"name": k, "count": sec_cnt[k], "amount_wan": round(sec_amt[k], 2)}
        for k in sorted(sec_cnt.keys(), key=lambda x: -sec_cnt[x])
    ]

    rebids = [
        {
            "cat": r["category"], "title": r["title"], "buyer": r.get("buyer") or "",
            "sector": r["sector"], "amt": r.get("win_wan") if r.get("win_wan") is not None else r.get("budget_wan"),
            "date": r["publish_date"], "pinmu": r["sub_pinmu"], "url": r["url"],
        }
        for r in rows if r["is_rebid"] == 1
    ]

    ss_rows = [r for r in rows if r["category"] == "单一来源"]
    ss_buyer_cnt = Counter(r["buyer"] for r in ss_rows if r.get("buyer"))
    single_source = {
        "total": len(ss_rows),
        "top_buyers": [{"name": k, "count": v} for k, v in ss_buyer_cnt.most_common(12)],
        "rows": [
            {
                "title": r["title"], "buyer": r.get("buyer") or "", "sector": r["sector"],
                "budget": r.get("budget_wan"), "date": r["publish_date"], "pinmu": r["sub_pinmu"], "url": r["url"],
            }
            for r in ss_rows[:120]
        ],
    }

    pq_rows = [
        {
            "title": r["title"], "buyer": r.get("buyer") or "", "sector": r["sector"],
            "budget": r.get("budget_wan"), "date": r["publish_date"], "pinmu": r["sub_pinmu"], "url": r["url"],
        }
        for r in rows if r["category"] == "资格预审"
    ]

    return {
        "meta": {
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "date_min": min(dates) if dates else "",
            "date_max": max(dates) if dates else "",
            "today": today,
            "total": len(rows),
            "gkzb": cat_counts["公开招标"],
            "zbgg": cat_counts["中标公告"],
            "cjgg": cat_counts["成交公告"],
            "gzgg": cat_counts["更正公告"],
            "total_win_wan": total_win,
            "expert_total": len(exp_projs),
            "it_count": sum(1 for r in rows if r["is_it"]),
            "lifecycle_multi": sum(1 for x in lifecycle if x["stages"] >= 2),
            "with_detail": sum(1 for r in rows if r["has_detail"]),
            "rebid_count": len(rebids),
            "single_source_count": len(ss_rows),
            "prequal_count": len(pq_rows),
            "radar_count": len(radar),
            "risk_count": len(risks),
            "fail_count": sum(1 for x in risks if x["is_fail"]),
            "dec_count": sum(1 for r in rows if (r.get("publish_date") or "").startswith("2026-12")),
        },
        "risks": risks,
        "top_fail_buyers": top_fail_buyers,
        "pricing_bench": pricing_bench,
        "discount_stats": discount_stats,
        "competitors": competitors,
        "buyer_prefs": buyer_prefs,
        "sectors": sectors,
        "rebids": rebids,
        "single_source": single_source,
        "prequal": pq_rows,
        "daily": daily,
        "types": [{"name": k, "count": v} for k, v in type_counts.most_common()],
        "top_pinmu": top_pinmu,
        "top_buyers": top_buyers,
        "top_winners": top_winners,
        "top_it_winners": top_it_winners,
        "top_agents": top_agents,
        "fee_tiers": fee_tiers,
        "experts": experts,
        "network": network,
        "radar": radar,
        "lifecycle": lifecycle[:600],
        "companies": companies,
        "ledger": ledger,
    }


def main():
    payload = build_payload()
    tpl = (config.ROOT_DIR / "web" / "template.html").read_text(encoding="utf-8")
    g2_js = (config.VENDOR_DIR / "g2.min.js").read_text(encoding="utf-8")
    out = tpl.replace("__G2_BUNDLE__", g2_js).replace(
        "__DASHBOARD_DATA__", json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    )
    out_path = config.OUTPUT_DIR / "ccgp_cockpit.html"
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path.write_text(out, encoding="utf-8")
    print(f"[DONE] CCGP Cockpit generated: {out_path} ({round(out_path.stat().st_size / 1024, 1)} KB)")


if __name__ == "__main__":
    main()
