#!/usr/bin/env python3
"""Generate standalone interactive CCGP Beijing Central Ministries Cockpit HTML."""

import json
import re
import sqlite3
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from html import unescape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config

IT_KEYWORDS = (
    "信息化", "信息系统", "软件", "数据库", "网络安全", "信息安全", "等保", "密评",
    "服务器", "存储", "算力", "云计算", "政务云", "大数据", "人工智能", "物联网",
    "视频监控", "机房", "数据中心", "系统集成", "电子政务", "数字化", "智慧",
    "信创", "交换机", "防火墙", "光纤", "弱电", "通信", "计算机", "集群",
)


def is_valid_code(code: str) -> bool:
    """Reject CCGP placeholder/truncated project codes such as '/', '2026-', 'ZKGSF'."""
    c = (code or "").strip()
    if len(c) < 5 or not re.search(r"\d", c):
        return False
    if c.endswith("-") or set(c) <= set("/-—_ "):
        return False
    return True


RE_CJK = re.compile(r"[\u4e00-\u9fa5]")
RE_BAD_WINNER = re.compile(r"(详见|见附件|汇总表|结果公告|名单详见|入围供应商清单|其他补充事宜|详见下表|附件)")


def is_valid_buyer(name: str) -> bool:
    """Anonymised placeholder buyer codes (zycgr..., SPD, QYZC-...) have no CJK characters."""
    b = (name or "").strip()
    return bool(b and RE_CJK.search(b))


def is_valid_winner(name: str) -> bool:
    w = (name or "").strip()
    if not w or w in ("-", "—", "无", "/", "详见公告"):
        return False
    if RE_BAD_WINNER.search(w):
        return False
    return True


FAIL_REASON_RULES = [
    ("有效投标不足三家", re.compile(
        r"(?:有效)?(?:投标人?|供应商|响应人|投标单位|递交投标文件).{0,10}?(?:不足|少于|未达)(?:三家|3家)"
        r"|不足三家|不足3家|无(?:有效)?(?:投标人|供应商|投标)|未收到.{0,6}响应")),
    ("资格/符合性审查未通过", re.compile(
        r"(?:符合性|资格性?|资格条件).{0,10}?(?:审查|不通过|未通过|不合格|不符)"
        r"|通过(?:符合性|资格性?)?审查.{0,10}?(?:不足|少于)|未通过.{0,6}审查")),
    ("采购需求/任务变更取消", re.compile(
        r"(?:采购需求|采购任务|采购计划|项目).{0,8}?(?:变更|调整|取消|撤销)"
        r"|重大变故|不再采购|取消(?:本次)?采购|因故(?:终止|取消)|预算安排调整")),
    ("报价/最高限价问题", re.compile(
        r"(?:报价|投标报价).{0,8}?(?:超过|超出|高于).{0,10}?(?:预算|限价)"
        r"|超(?:过)?(?:预算|最高限价)|最高限价.{0,8}?(?:不足|低于)|报价.{0,4}(?:超|无效)|超过采购预算")),
    ("质疑投诉/程序问题", re.compile(
        r"(?:因|受到|收到).{0,6}(?:质疑|投诉)|(?:质疑|投诉).{0,4}(?:成立|处理|事项|答复)"
        r"|质疑.{0,4}导致|投诉处理|招标文件.{0,10}?(?:歧义|错误|缺陷)|存在.{0,4}(?:歧义|错误)")),
]
FAIL_REASON_NAMES = [x[0] for x in FAIL_REASON_RULES] + ["其他/未说明"]


def detail_plain_text(html: str) -> str:
    h = re.sub(r"<script[^>]*>.*?</script>", " ", html, flags=re.S | re.I)
    h = re.sub(r"<style[^>]*>.*?</style>", " ", h, flags=re.S | re.I)
    return re.sub(r"\s+", "", unescape(re.sub(r"<[^>]+>", " ", h)))


def extract_fail_reason(doc_id: str):
    """Identify why a notice was cancelled/failed from its detail HTML; returns (label, snippet)."""
    p = config.DETAIL_DIR / f"{doc_id}.html"
    if not p.exists():
        return "其他/未说明", ""
    txt = detail_plain_text(p.read_text(encoding="utf-8", errors="ignore"))
    m = re.search(r"(?:项目)?(?:废标|流标|终止|失败)的?原因[：:]?(.{2,140})", txt)
    if m:
        sec = re.split(r"(?:三、|三\.|其他补充事宜|凡对本次公告|联系方式)", m.group(1))[0]
        sec = sec.strip("：: ，。;；")[:80]
    else:
        sec = ""
    hay = sec if sec else txt
    label = None
    for name, pat in FAIL_REASON_RULES:
        mm = pat.search(hay)
        if mm:
            label = name
            snippet = sec if sec else mm.group(0)[:60]
            break
    if label is None:
        return "其他/未说明", sec if sec else ""
    return label, snippet[:80]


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
        if is_valid_code(code) and r.get("budget_wan") and r["category"] == "公开招标":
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
        if not b or not is_valid_buyer(b):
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
        if not w or not is_valid_winner(w):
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
    fail_reason_cnt = Counter()
    for r in rows:
        t = r.get("title") or ""
        is_fail = 1 if re.search(r"(废标|终止|流标|取消|失败)", t) else 0
        is_corr = 1 if (r["category"] == "更正公告" or re.search(r"(更正|延期|变更)", t)) else 0
        if not is_fail and not is_corr:
            continue
        if is_fail and r.get("buyer") and is_valid_buyer(r["buyer"]):
            fail_buyer_cnt[r["buyer"]] += 1
        reason, snippet = extract_fail_reason(r["doc_id"]) if is_fail else ("", "")
        if is_fail:
            fail_reason_cnt[reason or "其他/未说明"] += 1
        risks.append({
            "cat": r["category"], "title": t, "buyer": r.get("buyer") or "",
            "sector": r["sector"], "pinmu": r["sub_pinmu"],
            "kind": "废标/终止/流标" if is_fail else "更正/延期/变更",
            "is_fail": is_fail,
            "reason": reason, "snippet": snippet,
            "date": r["publish_date"], "url": r["url"],
        })
    top_fail_buyers = [{"name": k, "count": v} for k, v in fail_buyer_cnt.most_common(12)]
    fail_total = sum(fail_reason_cnt.values())
    fail_reason_cats = [
        {"name": k, "count": fail_reason_cnt[k], "pct": round(fail_reason_cnt[k] / fail_total * 100, 1) if fail_total else 0}
        for k in FAIL_REASON_NAMES if fail_reason_cnt.get(k)
    ]
    fail_reason_cats.sort(key=lambda x: (x["name"] == "其他/未说明", -x["count"]))
    fail_reason_payload = {
        "total": fail_total,
        "labeled": fail_total - fail_reason_cnt.get("其他/未说明", 0),
        "labeled_pct": round((fail_total - fail_reason_cnt.get("其他/未说明", 0)) / fail_total * 100, 1) if fail_total else 0,
        "cats": fail_reason_cats,
        "top_buyers": top_fail_buyers,
    }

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
        if r.get("winner") and is_valid_winner(r["winner"]):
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
        if is_valid_code(code):
            pgroups[code].append(r)
    lifecycle = []
    for code, items in pgroups.items():
        items_s = sorted(items, key=lambda x: (x["publish_date"], x["doc_id"]))
        cats = {x["category"] for x in items_s}
        has_bid = any(c in cats for c in ("公开招标", "询价公告", "竞争性谈判", "资格预审"))
        has_corr = "更正公告" in cats
        has_win = any(c in cats for c in ("中标公告", "成交公告"))
        is_term = any(re.search(r"(废标|终止|流标|取消|失败)", x.get("title") or "") for x in items_s)
        partial_term = 1 if (has_win and is_term) else 0
        if has_win:
            status = "已中标"
        elif is_term:
            status = "已终止"
        elif has_corr:
            status = "已更正"
        else:
            status = "招标中"
        budgets = [x["budget_wan"] for x in items_s if x.get("budget_wan") and x["budget_wan"] > 0]
        budget = max(budgets) if budgets else None
        win_vals = [x["win_wan"] for x in items_s if x["category"] in ("中标公告", "成交公告") and x.get("win_wan") and x["win_wan"] > 0]
        win = sum(win_vals) if win_vals else None
        win_by_supplier = defaultdict(float)
        for x in items_s:
            if x["category"] in ("中标公告", "成交公告") and x.get("winner") and is_valid_winner(x["winner"]):
                win_by_supplier[x["winner"]] += x.get("win_wan") or 0
        ranked_sup = sorted(win_by_supplier.items(), key=lambda kv: -kv[1])
        if len(ranked_sup) > 1:
            winner_disp = f"{ranked_sup[0][0]} 等{len(ranked_sup)}家"
        elif ranked_sup:
            winner_disp = ranked_sup[0][0]
        else:
            winner_disp = ""
        savings = round((budget - win) / budget * 100, 2) if (budget and win and 0 < win <= budget * 1.05) else None
        lifecycle.append({
            "code": code,
            "title": items_s[0]["title"],
            "status": status,
            "partial_term": partial_term,
            "ptype": items_s[0]["top_type"],
            "buyer": next((x["buyer"] for x in items_s if x.get("buyer")), ""),
            "winner": winner_disp,
            "top_supplier": ranked_sup[0][0] if ranked_sup else "",
            "winners_n": len(ranked_sup),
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
    lifecycle.sort(key=lambda x: (x["last_date"] or "", x["stages"], x["notice_count"]), reverse=True)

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
        if not w or not is_valid_winner(w) or r["category"] not in ("中标公告", "成交公告"):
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
        if not b or not is_valid_buyer(b):
            continue
        bp = bpref_raw[b]
        bp["proj"] += 1
        if p["status"] == "已中标":
            bp["win"] += 1
        elif p["status"] == "已终止":
            bp["term"] += 1
        if p.get("top_supplier"):
            bp["winners"][p["top_supplier"]] += 1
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

    # ============================================================
    # New view 1: 预算 -> 中标 节约率分析 (project-level linkage)
    # ============================================================
    TENDER_CATS = ("公开招标", "询价公告", "竞争性谈判", "资格预审")

    def _stat_block(vals):
        return {
            "n": len(vals),
            "med": pct_val(vals, 0.50),
            "p25": pct_val(vals, 0.25),
            "p75": pct_val(vals, 0.75),
            "avg": round(sum(vals) / len(vals), 2) if vals else None,
        }

    code_agg = {}
    for r in rows:
        code = (r.get("project_code") or "").strip()
        if not is_valid_code(code):
            continue
        ca = code_agg.get(code)
        if ca is None:
            ca = code_agg[code] = {
                "budget": 0.0, "wins": {}, "buyer": "", "agents": Counter(),
                "ptype": "", "pinmu": "", "title": "", "win_date": "",
                "win_url": "", "winner": "", "fail": 0, "corr": 0,
                "fee": 0.0, "bid_date": "",
            }
        d = r.get("publish_date") or ""
        cat = r["category"]
        if not ca["title"]:
            ca["title"] = r.get("title") or ""
        if cat in TENDER_CATS and (not ca["bid_date"] or d < ca["bid_date"]):
            ca["bid_date"] = d
        if r.get("budget_wan") and r["budget_wan"] > ca["budget"]:
            ca["budget"] = r["budget_wan"]
        if cat in ("中标公告", "成交公告") and r.get("win_wan") and r["win_wan"] > 0:
            key = (r.get("winner") or "", round(r["win_wan"], 2))
            ca["wins"][key] = r["win_wan"]
            if not ca["win_date"] or d >= ca["win_date"]:
                ca["win_date"] = d
                ca["win_url"] = r["url"]
                ca["winner"] = r.get("winner") or ""
        if r.get("agency_fee_wan") and r["agency_fee_wan"] > ca["fee"]:
            ca["fee"] = r["agency_fee_wan"]
        if r.get("buyer") and not ca["buyer"]:
            ca["buyer"] = r["buyer"]
        if r.get("agent"):
            ca["agents"][r["agent"]] += 1
        if r.get("sub_pinmu") and r["sub_pinmu"] != "未分类" and (not ca["pinmu"] or ca["pinmu"] == "未分类"):
            ca["pinmu"] = r["sub_pinmu"]
        if not ca["ptype"] and cat in TENDER_CATS:
            ca["ptype"] = r["top_type"]
        if cat == "更正公告" or re.search(r"(更正|延期|变更)", r.get("title") or ""):
            ca["corr"] = 1
        if re.search(r"(废标|终止|流标|取消|失败)", r.get("title") or ""):
            ca["fail"] = 1

    code_recs = []
    for code, ca in code_agg.items():
        vals = list(ca["wins"].values())
        win = (sum(vals) if len(vals) > 1 else vals[0]) if vals else None
        budget = ca["budget"] if ca["budget"] > 0 else None
        rate = None
        if budget and win and win > 0 and 0.3 <= win / budget <= 1.05:
            rate = round((budget - win) / budget * 100, 2)
        if not ca["ptype"]:
            ca["ptype"] = parse_top_type(ca["pinmu"], ca["title"])
        code_recs.append({
            "code": code, "title": ca["title"], "buyer": ca["buyer"],
            "agent": ca["agents"].most_common(1)[0][0] if ca["agents"] else "",
            "ptype": ca["ptype"], "pinmu": ca["pinmu"] or "未分类",
            "budget": round(budget, 2) if budget else None,
            "win": round(win, 2) if win else None,
            "rate": rate, "saved": round(budget - win, 2) if (budget and win and rate is not None) else None,
            "fail": ca["fail"], "corr": ca["corr"],
            "fee": round(ca["fee"], 2) if ca["fee"] else None,
            "bid_date": ca["bid_date"], "win_date": ca["win_date"],
            "url": ca["win_url"], "winner": ca["winner"],
        })

    # ============================================================
    # New intelligence: 采购节奏预测 / 门槛×流标率 / 价格趋势 / 废标重招追踪
    # ============================================================
    today_dt = datetime.strptime(today, "%Y-%m-%d").date()

    # 1) Buyer × pinmu recurring tender rhythm
    rhythm_combo = defaultdict(list)
    for c in code_recs:
        b, pm, bd = (c.get("buyer") or "").strip(), c.get("pinmu") or "", c.get("bid_date") or ""
        if not b or not is_valid_buyer(b) or pm == "未分类" or not bd:
            continue
        rhythm_combo[(b, pm)].append({
            "d": bd[:10], "budget": c.get("budget") or 0.0, "win": c.get("win") or 0.0,
        })
    rhythm_combos = []
    for (b, pm), ps in rhythm_combo.items():
        if len(ps) < 3:
            continue
        ds = sorted(x["d"] for x in ps)
        if ds[-1] < "2026-07-01":
            continue
        gaps = []
        for d1, d2 in zip(ds, ds[1:]):
            try:
                g = (datetime.strptime(d2, "%Y-%m-%d") - datetime.strptime(d1, "%Y-%m-%d")).days
            except Exception:
                continue
            if 0 < g <= 365:
                gaps.append(g)
        if len(gaps) < 2:
            continue
        med = statistics.median(gaps)
        if not (14 <= med <= 365):
            continue
        last_d = datetime.strptime(ds[-1], "%Y-%m-%d").date()
        next_d = last_d + timedelta(days=round(med))
        days_until = (next_d - today_dt).days
        budgets = [x["budget"] for x in ps if x["budget"]]
        rhythm_combos.append({
            "buyer": b, "pinmu": pm, "n": len(ps), "interval": round(med),
            "last_date": ds[-1], "next_date": next_d.isoformat(),
            "days_until": days_until, "overdue": 1 if days_until < 0 else 0,
            "avg_budget": round(sum(budgets) / len(budgets), 1) if budgets else None,
            "total_win": round(sum(x["win"] for x in ps), 1),
        })
    rhythm_combos.sort(key=lambda x: (1 if x["days_until"] < 0 else 0, abs(x["days_until"]), -x["n"]))
    rhythm_months = []
    rh_month_map = defaultdict(lambda: Counter())
    for r in rows:
        d = r.get("publish_date") or ""
        if r["category"] in TENDER_CATS and d.startswith("2026-"):
            rh_month_map[d[:7]][r["sector"]] += 1
    for m in [f"2026-{i:02d}" for i in range(1, 13)]:
        mc = rh_month_map.get(m, Counter())
        rhythm_months.append({
            "month": m[5:] + "月", "total": sum(mc.values()),
            "部委/机关/其他": mc.get("部委/机关/其他", 0), "高校": mc.get("高校", 0),
            "科研院所": mc.get("科研院所", 0), "医院": mc.get("医院", 0),
        })
    rhythm_upcoming90 = sum(1 for x in rhythm_combos if 0 <= x["days_until"] <= 90)
    rhythm_payload = {
        "kpi": {
            "combos": len(rhythm_combos), "upcoming90": rhythm_upcoming90,
            "overdue": sum(1 for x in rhythm_combos if x["days_until"] < 0),
            "buyers": len({x["buyer"] for x in rhythm_combos}),
            "peak_month": max(rhythm_months, key=lambda x: x["total"])["month"] if rhythm_months else "—",
        },
        "combos": rhythm_combos,
        "months": rhythm_months,
    }

    # 2) Price trend by official sub-pinmu (monthly median contract amount)
    pt_months = [f"2026-{i:02d}" for i in range(1, 13)]
    pt_raw = defaultdict(lambda: defaultdict(list))
    for r in rows:
        d = r.get("publish_date") or ""
        w = r.get("win_wan")
        pm = r.get("sub_pinmu") or "未分类"
        if r["category"] in ("中标公告", "成交公告") and w and 0 < w < 100000 and pm != "未分类" and d.startswith("2026-"):
            pt_raw[pm][d[:7]].append(w)
    pt_items = []
    for pm, mmap in pt_raw.items():
        all_vals = [v for vs in mmap.values() for v in vs]
        n = len(all_vals)
        active_months = sum(1 for vs in mmap.values() if len(vs) >= 2)
        if n < 30 or active_months < 8:
            continue
        q3 = [v for m in ("2026-07", "2026-08", "2026-09") for v in mmap.get(m, [])]
        q4 = [v for m in ("2026-10", "2026-11", "2026-12") for v in mmap.get(m, [])]
        if not q3 or not q4:
            continue
        q3m, q4m = statistics.median(q3), statistics.median(q4)
        chg = round((q4m - q3m) / q3m * 100, 1) if q3m else None
        series = []
        for m in pt_months:
            vs = mmap.get(m, [])
            series.append({
                "m": m[5:] + "月", "n": len(vs),
                "med": round(statistics.median(vs), 1) if vs else None,
                "avg": round(sum(vs) / len(vs), 1) if vs else None,
            })
        pt_items.append({
            "pinmu": pm, "n": n, "total_wan": round(sum(all_vals), 1),
            "med_win": round(statistics.median(all_vals), 1),
            "q3_med": round(q3m, 1), "q4_med": round(q4m, 1), "chg_pct": chg,
            "series": series,
        })
    pt_items.sort(key=lambda x: -x["n"])
    pt_with_chg = [x for x in pt_items if x["chg_pct"] is not None]
    pt_max_up = max(pt_with_chg, key=lambda x: x["chg_pct"]) if pt_with_chg else None
    pt_max_down = min(pt_with_chg, key=lambda x: x["chg_pct"]) if pt_with_chg else None
    price_trend_payload = {
        "kpi": {
            "n": len(pt_items),
            "up": sum(1 for x in pt_with_chg if x["chg_pct"] >= 10),
            "down": sum(1 for x in pt_with_chg if x["chg_pct"] <= -10),
            "max_up": {"pinmu": pt_max_up["pinmu"], "chg": pt_max_up["chg_pct"]} if pt_max_up else None,
            "max_down": {"pinmu": pt_max_down["pinmu"], "chg": pt_max_down["chg_pct"]} if pt_max_down else None,
        },
        "months": pt_months,
        "items": pt_items,
    }

    # 3) Threshold conditions vs project failure (built from threshold rows below)
    # 4) Retender-after-failure funnel (from project groups)
    fail_projects = retendered = won_after = 0
    ret_gaps = []
    ret_rows = []
    code_rec_map = {c["code"]: c for c in code_recs}
    for code, items in pgroups.items():
        items_s = sorted(items, key=lambda x: (x.get("publish_date") or "", x.get("doc_id") or ""))
        fail_ev = [x for x in items_s if re.search(r"(废标|终止|流标|取消|失败)", x.get("title") or "")]
        if not fail_ev:
            continue
        fail_projects += 1
        first_fail = fail_ev[0].get("publish_date") or ""
        after_t = [x for x in items_s if (x.get("publish_date") or "") > first_fail and x["category"] in TENDER_CATS]
        after_w = [x for x in items_s if (x.get("publish_date") or "") > first_fail and x["category"] in ("中标公告", "成交公告")]
        if not after_t:
            continue
        retendered += 1
        first_ret = after_t[0].get("publish_date") or ""
        gap = None
        try:
            gap = (datetime.strptime(first_ret[:10], "%Y-%m-%d") - datetime.strptime(first_fail[:10], "%Y-%m-%d")).days
            if 0 <= gap <= 365:
                ret_gaps.append(gap)
        except Exception:
            pass
        if after_w:
            won_after += 1
            outcome = "已重招中标"
        else:
            last_fail = max((x.get("publish_date") or "") for x in fail_ev)
            after_fail2 = any((x.get("publish_date") or "") > first_ret and re.search(r"(废标|终止|流标|取消|失败)", x.get("title") or "") for x in items_s)
            outcome = "再次废标/终止" if after_fail2 else "重招招标中"
        rec = code_rec_map.get(code, {})
        ret_rows.append({
            "code": code, "title": rec.get("title") or items_s[0].get("title") or "",
            "buyer": rec.get("buyer") or next((x.get("buyer") for x in items_s if x.get("buyer")), ""),
            "pinmu": rec.get("pinmu") or next((x.get("sub_pinmu") for x in items_s if x.get("sub_pinmu")), "未分类"),
            "first_fail": first_fail, "fail_cnt": len(fail_ev),
            "ret_cnt": len(after_t), "first_retender": first_ret, "gap_days": gap,
            "outcome": outcome, "won": 1 if after_w else 0,
            "win": rec.get("win"), "winner": rec.get("winner") or "",
            "savings": rec.get("rate"), "last_date": items_s[-1].get("publish_date") or "",
        })
    ret_rows.sort(key=lambda x: (x["first_retender"] or "", x["code"]), reverse=True)
    retender_payload = {
        "kpi": {
            "fail_projects": fail_projects, "retendered": retendered,
            "retender_rate": round(retendered / fail_projects * 100, 1) if fail_projects else 0,
            "won_after": won_after,
            "win_rate": round(won_after / retendered * 100, 1) if retendered else 0,
            "med_gap": round(statistics.median(ret_gaps), 1) if ret_gaps else None,
            "gap_n": len(ret_gaps),
        },
        "funnel": [
            {"stage": "废标/终止项目", "n": fail_projects},
            {"stage": "再次发布招标", "n": retendered},
            {"stage": "重招后中标/成交", "n": won_after},
        ],
        "rows": ret_rows,
    }

    sv_pairs = [c for c in code_recs if c["rate"] is not None]
    sv_rates = [c["rate"] for c in sv_pairs]
    sv_total_budget = sum(c["budget"] for c in sv_pairs)
    sv_total_win = sum(c["win"] for c in sv_pairs)
    sv_total_saved = sum(c["saved"] for c in sv_pairs)

    sv_hist_bins = [(-100, 0, "≤0%"), (0, 1, "0-1%"), (1, 2, "1-2%"), (2, 3, "2-3%"),
                    (3, 5, "3-5%"), (5, 8, "5-8%"), (8, 12, "8-12%"),
                    (12, 20, "12-20%"), (20, 30, "20-30%"), (30, 101, ">30%")]
    sv_hist = []
    for lo, hi, label in sv_hist_bins:
        cnt = sum(1 for x in sv_rates if lo < x <= hi) if lo >= 0 else sum(1 for x in sv_rates if x <= hi)
        sv_hist.append({"bucket": label, "count": cnt})

    sv_by_type = []
    for tp in ("货物类", "服务类", "工程类"):
        st = _stat_block([c["rate"] for c in sv_pairs if c["ptype"] == tp])
        st["name"] = tp
        sv_by_type.append(st)

    def _group_savings(key_fn, min_n, limit):
        g = defaultdict(list)
        for c in sv_pairs:
            k = key_fn(c)
            if k:
                g[k].append(c)
        out = []
        for k, cs in g.items():
            if len(cs) < min_n:
                continue
            rates = [x["rate"] for x in cs]
            item = _stat_block(rates)
            item.update({
                "name": k, "saved_wan": round(sum(x["saved"] for x in cs), 2),
                "budget_wan": round(sum(x["budget"] for x in cs), 2),
                "win_wan": round(sum(x["win"] for x in cs), 2),
                "weighted_rate": round((1 - sum(x["win"] for x in cs) / sum(x["budget"] for x in cs)) * 100, 2),
            })
            out.append(item)
        out.sort(key=lambda x: (-x["n"], -(x["med"] or 0)))
        return out[:limit]

    sv_by_pinmu = _group_savings(lambda c: c["pinmu"] if c["pinmu"] != "未分类" else "", 5, 40)
    sv_by_buyer = _group_savings(lambda c: c["buyer"] if is_valid_buyer(c["buyer"]) else "", 5, 40)
    sv_by_agent = _group_savings(
        lambda c: c["agent"] if c["agent"] not in ("", "详见公告正文", "详见公告", "无", "-") else "", 8, 30)

    sv_top = sorted([c for c in sv_pairs if c["saved"] is not None], key=lambda x: -x["saved"])[:30]
    sv_top_rows = [
        {"title": c["title"], "date": c["win_date"] or "", "buyer": c["buyer"], "winner": c["winner"],
         "pinmu": c["pinmu"], "ptype": c["ptype"], "budget": c["budget"], "win": c["win"],
         "rate": c["rate"], "saved": c["saved"], "url": c["url"]}
        for c in sv_top
    ]
    savings_payload = {
        "kpi": {
            "n": len(sv_pairs), "med": pct_val(sv_rates, 0.50), "p25": pct_val(sv_rates, 0.25),
            "p75": pct_val(sv_rates, 0.75),
            "avg": round(sum(sv_rates) / len(sv_rates), 2) if sv_rates else None,
            "total_budget": round(sv_total_budget, 2), "total_win": round(sv_total_win, 2),
            "total_saved": round(sv_total_saved, 2),
            "zero_share": round(sum(1 for x in sv_rates if x <= 0.5) / len(sv_rates) * 100, 1) if sv_rates else 0,
            "high_share": round(sum(1 for x in sv_rates if x >= 20) / len(sv_rates) * 100, 1) if sv_rates else 0,
        },
        "hist": sv_hist,
        "by_type": sv_by_type,
        "by_pinmu": sv_by_pinmu,
        "by_buyer": sv_by_buyer,
        "by_agent": sv_by_agent,
        "top_rows": sv_top_rows,
    }

    # ============================================================
    # New view 3: 代理机构红黑榜 (agency scoreboard)
    # ============================================================
    ag_raw = {}
    for c in code_recs:
        a = c["agent"]
        if not a or a in ("详见公告正文", "详见公告", "无", "-"):
            continue
        g = ag_raw.get(a)
        if g is None:
            g = ag_raw[a] = {"proj": 0, "win_cnt": 0, "win_total": 0.0, "budget_total": 0.0,
                             "saved": 0.0, "rates": [], "fail": 0, "corr": 0,
                             "fee_total": 0.0, "fee_rates": [], "cycles": []}
        g["proj"] += 1
        if c["win"]:
            g["win_cnt"] += 1
            g["win_total"] += c["win"]
        if c["budget"]:
            g["budget_total"] += c["budget"]
        if c["rate"] is not None:
            g["rates"].append(c["rate"])
            g["saved"] += max(0.0, c["saved"] or 0.0)
        if c["fail"]:
            g["fail"] += 1
        if c["corr"]:
            g["corr"] += 1
        if c["fee"]:
            g["fee_total"] += c["fee"]
            if c["win"] and c["win"] > 0:
                fr = c["fee"] / c["win"] * 100
                if 0.05 <= fr <= 10:
                    g["fee_rates"].append(fr)
        if c["bid_date"] and c["win_date"]:
            try:
                dd = (datetime.strptime(c["win_date"][:10], "%Y-%m-%d") - datetime.strptime(c["bid_date"][:10], "%Y-%m-%d")).days
                if 0 <= dd <= 180:
                    g["cycles"].append(dd)
            except Exception:
                pass

    ag_board = []
    for a, g in ag_raw.items():
        if g["proj"] < 3:
            continue
        settled = g["win_cnt"] + g["fail"]
        ag_board.append({
            "name": a, "proj": g["proj"], "win_cnt": g["win_cnt"],
            "win_total": round(g["win_total"], 2), "budget_total": round(g["budget_total"], 2),
            "saved_total": round(g["saved"], 2),
            "med_saving": pct_val(g["rates"], 0.50),
            "avg_fee_rate": round(sum(g["fee_rates"]) / len(g["fee_rates"]), 2) if g["fee_rates"] else None,
            "fee_total": round(g["fee_total"], 2),
            "fail_cnt": g["fail"],
            "fail_rate": round(g["fail"] / settled * 100, 1) if settled else 0.0,
            "corr_cnt": g["corr"],
            "corr_rate": round(g["corr"] / g["proj"] * 100, 1) if g["proj"] else 0.0,
            "avg_cycle": round(sum(g["cycles"]) / len(g["cycles"]), 1) if g["cycles"] else None,
        })
    ag_board.sort(key=lambda x: (-x["proj"], -x["win_total"]))
    ag_board = ag_board[:100]
    ag_all_win = sum(x["win_total"] for x in ag_board)
    ag_top10_win = sum(x["win_total"] for x in sorted(ag_board, key=lambda x: -x["win_total"])[:10])
    ag_all_settled = sum(x["win_cnt"] + x["fail_cnt"] for x in ag_board)
    ag_all_fail = sum(x["fail_cnt"] for x in ag_board)
    ag_fee_sum = sum(x["fee_total"] for x in ag_board)
    ag_win_for_fee = sum(g["win_total"] for g in ag_raw.values())
    agency_kpi = {
        "count": len(ag_board),
        "top10_share": round(ag_top10_win / ag_all_win * 100, 1) if ag_all_win else 0,
        "fail_rate": round(ag_all_fail / ag_all_settled * 100, 1) if ag_all_settled else 0,
        "fee_rate": round(ag_fee_sum / ag_win_for_fee * 100, 2) if ag_win_for_fee else 0,
        "fee_total": round(ag_fee_sum, 2),
    }

    # ============================================================
    # New view 2: 投标门槛体检 (full-text qualification radar)
    # ============================================================
    RE_SME = re.compile(r"(?<!非)专门面向中小")
    RE_JOINT_Y = re.compile(r"(?<!不)(?:接受|允许)[）)]?联合体")
    RE_JOINT_N = re.compile(r"不接受[）)]?联合体|不允许联合体|联合体[^。\n]{0,10}?不允许")
    RE_IMP_N = re.compile(r"不接受(?:采购)?进口|不允许(?:采购)?进口|进口[^。\n]{0,6}(?:不接受|不允许)")
    RE_IMP_Y = re.compile(r"(?<!是否)(?<!不)(?:接受|允许)(?:采购)?进口")
    RE_SPEC = re.compile(r"特定资格要求")
    RE_SPEC_NONE = re.compile(r"特定资格要求[：:](?:无|/|（无）|\(无\))")
    RE_CREDIT = re.compile(r"信用记录")

    def _detail_text(html: str) -> str:
        h = re.sub(r"<script[^>]*>.*?</script>", " ", html, flags=re.S | re.I)
        h = re.sub(r"<style[^>]*>.*?</style>", " ", h, flags=re.S | re.I)
        h = re.sub(r"</?(?:p|div|tr|li|br|h[1-6]|td|th)[^>]*>", "\n", h, flags=re.I)
        t = unescape(re.sub(r"<[^>]+>", " ", h))
        return re.sub(r"[\s\u00a0\u3000]+", " ", t)

    th_rows = []
    th_tot = Counter()
    for r in rows:
        if r["category"] not in TENDER_CATS:
            continue
        dp = config.DETAIL_DIR / f"{r['doc_id']}.html"
        if not dp.exists() or dp.stat().st_size <= 500:
            continue
        try:
            txt = _detail_text(dp.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            continue
        tn = txt.replace(" ", "")
        sme = 1 if RE_SME.search(tn) else 0
        jy, jn = bool(RE_JOINT_Y.search(tn)), bool(RE_JOINT_N.search(tn))
        joint = 1 if (jy and not jn) else 0
        ineg, iy = bool(RE_IMP_N.search(tn)), bool(RE_IMP_Y.search(tn))
        imp_no = 1 if ineg else 0
        imp_yes = 1 if (iy and not ineg) else 0
        spec = 1 if (RE_SPEC.search(tn) and not RE_SPEC_NONE.search(tn)) else 0
        credit = 1 if RE_CREDIT.search(tn) else 0
        mask = sme | (joint << 1) | (imp_yes << 2) | (imp_no << 3) | (spec << 4) | (credit << 5)
        th_tot["n"] += 1
        th_tot["sme"] += sme
        th_tot["joint"] += joint
        th_tot["imp_yes"] += imp_yes
        th_tot["imp_no"] += imp_no
        th_tot["spec"] += spec
        th_tot["credit"] += credit
        th_rows.append({
            "i": r["doc_id"], "t": r["title"], "d": r["publish_date"], "b": r.get("buyer") or "",
            "s": r["sector"], "p": r["sub_pinmu"], "a": r.get("budget_wan"), "o": r.get("open_time") or "",
            "c": r.get("project_code") or "", "f": mask, "u": r["url"],
        })
    th_rows.sort(key=lambda x: (x["d"], x["i"]), reverse=True)

    def _pct(c):
        return round(th_tot[c] / th_tot["n"] * 100, 1) if th_tot["n"] else 0.0

    th_sec = defaultdict(lambda: {"n": 0, "sme": 0, "joint": 0, "spec": 0})
    for x in th_rows:
        fs = x["f"]
        g = th_sec[x["s"]]
        g["n"] += 1
        g["sme"] += fs & 1
        g["joint"] += (fs >> 1) & 1
        g["spec"] += (fs >> 4) & 1
    th_sector_rows = [
        {"name": k, "n": v["n"],
         "sme_pct": round(v["sme"] / v["n"] * 100, 1) if v["n"] else 0,
         "joint_pct": round(v["joint"] / v["n"] * 100, 1) if v["n"] else 0,
         "spec_pct": round(v["spec"] / v["n"] * 100, 1) if v["n"] else 0}
        for k, v in sorted(th_sec.items(), key=lambda kv: -kv[1]["n"])
    ]
    th_pm = defaultdict(lambda: {"n": 0, "sme": 0, "joint": 0, "spec": 0, "imp_yes": 0})
    for x in th_rows:
        if x["p"] == "未分类":
            continue
        g = th_pm[x["p"]]
        fs = x["f"]
        g["n"] += 1
        g["sme"] += fs & 1
        g["joint"] += (fs >> 1) & 1
        g["imp_yes"] += (fs >> 2) & 1
        g["spec"] += (fs >> 4) & 1
    th_pinmu_rows = sorted([
        {"name": k, "n": v["n"],
         "sme_pct": round(v["sme"] / v["n"] * 100, 1),
         "joint_pct": round(v["joint"] / v["n"] * 100, 1),
         "spec_pct": round(v["spec"] / v["n"] * 100, 1),
         "imp_pct": round(v["imp_yes"] / v["n"] * 100, 1)}
        for k, v in th_pm.items() if v["n"] >= 15
    ], key=lambda x: -x["n"])[:40]

    # Threshold conditions vs settled project outcome (project-level dedup)
    th_flags_by_code = defaultdict(int)
    for x in th_rows:
        if is_valid_code(x.get("c") or ""):
            th_flags_by_code[x["c"].strip()] |= x["f"]
    TH_COND = [("专门面向中小企业", 0), ("接受联合体", 1), ("接受采购进口", 2), ("不接受进口", 3),
               ("特定资格要求", 4), ("信用记录要求", 5)]
    th_out_raw = defaultdict(lambda: {"n": 0, "win_only": 0, "fail_only": 0, "both": 0})
    th_overall = {"n": 0, "fail_only": 0, "both": 0, "win_only": 0}
    for code, mask in th_flags_by_code.items():
        items = pgroups.get(code)
        if not items:
            continue
        win = any(x["category"] in ("中标公告", "成交公告") for x in items)
        fail = any(re.search(r"(废标|终止|流标|取消|失败)", x.get("title") or "") for x in items)
        if not win and not fail:
            continue
        if win and fail:
            kind = "both"
        elif win:
            kind = "win_only"
        else:
            kind = "fail_only"
        th_overall["n"] += 1
        th_overall[kind] += 1
        buckets = [idx for _, idx in TH_COND if mask & (1 << idx)]
        if not buckets:
            buckets = [-1]
        for idx in buckets:
            g = th_out_raw[idx]
            g["n"] += 1
            g[kind] += 1

    def _th_out_item(name, g, is_base=False):
        n = g["n"] or 1
        return {
            "name": name, "n": g["n"], "is_base": 1 if is_base else 0,
            "win_only": g["win_only"], "fail_only": g["fail_only"], "both": g["both"],
            "fail_only_rate": round(g["fail_only"] / n * 100, 1),
            "fail_any_rate": round((g["fail_only"] + g["both"]) / n * 100, 1),
            "settled_rate": round((g["win_only"] + g["both"]) / n * 100, 1),
            "lift": round((g["fail_only"] / n * 100) - (th_overall["fail_only"] / (th_overall["n"] or 1) * 100), 1),
        }

    th_out_rows = [_th_out_item("无上述门槛", th_out_raw[-1], is_base=True)] if th_out_raw.get(-1) else []
    th_out_rows += [_th_out_item(name, th_out_raw[idx]) for name, idx in TH_COND if th_out_raw.get(idx)]
    thresholds_outcomes = {
        "overall": {
            "n": th_overall["n"],
            "fail_only_rate": round(th_overall["fail_only"] / (th_overall["n"] or 1) * 100, 1),
            "fail_any_rate": round((th_overall["fail_only"] + th_overall["both"]) / (th_overall["n"] or 1) * 100, 1),
        },
        "rows": th_out_rows,
    }

    thresholds_payload = {
        "kpi": {
            "n": th_tot["n"], "sme_pct": _pct("sme"), "joint_pct": _pct("joint"),
            "imp_pct": _pct("imp_yes"), "impno_pct": _pct("imp_no"),
            "spec_pct": _pct("spec"), "credit_pct": _pct("credit"),
        },
        "sectors": th_sector_rows,
        "pinmus": th_pinmu_rows,
        "rows": th_rows,
        "outcomes": thresholds_outcomes,
    }

    # ============================================================
    # New view 4: 续约到期日历 (contract expiry radar from full text)
    # ============================================================
    RENEW_KW = r"(?:合同履行期限|履行期限|服务期限|服务期|合同期限|服务周期|租赁期限|租赁期|承租年限)"
    RE_RN_RANGE = re.compile(RENEW_KW + r"[^。；\n]{0,25}?(?:自|从)?\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*(?:至|到|—|-|~)\s*(?:(\d{4})\s*年\s*)?(\d{1,2})\s*月\s*(\d{1,2})\s*日")
    RE_RN_DUR = re.compile(RENEW_KW + r"[^。；\n]{0,20}?(?:为|：|:)?\s*(\d+)\s*(年|个月|月|日历天|天|日)")
    RE_RN_BAD = re.compile(r"(团队人数|服务要求|评审|投标标的|项目经理|评分|资格条件|年度印数|主要标的|项目概况|获取招标文件|提交投标文件|投标文件|项目需求)")
    RE_RN_APPROX = re.compile(r"(不低于|不超过|最长|最短|至多|至少|以内|以上)")
    RN_CATS = ("中标公告", "成交公告", "公开招标", "询价公告", "竞争性谈判", "资格预审")
    rn_map = {}
    rn_parsed = 0
    for r in rows:
        cat = r["category"]
        if cat not in RN_CATS:
            continue
        raw_code = (r.get("project_code") or "").strip()
        code = raw_code if is_valid_code(raw_code) else ("D" + r["doc_id"])
        dp = config.DETAIL_DIR / f"{r['doc_id']}.html"
        if not dp.exists():
            continue
        try:
            tn = _detail_text(dp.read_text(encoding="utf-8", errors="ignore")).replace(" ", "")
        except Exception:
            continue
        typ = None
        end_d = None
        days = None
        quote = ""
        m = RE_RN_RANGE.search(tn)
        if m and not RE_RN_BAD.search(m.group(0)):
            try:
                s_d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                e_y = int(m.group(4)) if m.group(4) else int(m.group(1))
                e_d = date(e_y, int(m.group(5)), int(m.group(6)))
                if s_d <= e_d and 2018 <= e_d.year <= 2045:
                    typ, end_d, quote = "range", e_d, m.group(0)[:72]
            except Exception:
                typ = None
        if typ is None:
            m = RE_RN_DUR.search(tn)
            if m and not RE_RN_BAD.search(m.group(0)) and not RE_RN_APPROX.search(m.group(0)):
                n = int(m.group(1))
                unit = m.group(2)
                if unit == "年":
                    if 1 <= n <= 10:
                        days = n * 365
                elif unit in ("个月", "月"):
                    if 1 <= n <= 120:
                        days = n * 30
                else:
                    if 7 <= n <= 3650:
                        days = n
                if days:
                    typ = "dur"
                    quote = m.group(0)[:72]
        if typ is None:
            continue
        rn_parsed += 1
        dstr = (r.get("publish_date") or "")[:10]
        try:
            d0 = datetime.strptime(dstr, "%Y-%m-%d").date()
        except Exception:
            continue
        g = rn_map.get(code)
        if g is None:
            g = rn_map[code] = {"win_title": "", "tender_title": "", "buyer": "", "sector": r["sector"],
                                "ptype": r["top_type"], "pinmu": r["sub_pinmu"], "win_date": None,
                                "tender_date": None, "winner": "", "win": None, "url": r["url"],
                                "rng": None, "win_dur": None, "tender_dur": None}
        if cat in ("中标公告", "成交公告"):
            if g["win_date"] is None or d0 >= g["win_date"]:
                g["win_date"] = d0
                g["win_title"] = r["title"]
                g["url"] = r["url"]
                if r.get("winner"):
                    g["winner"] = r["winner"]
                if r.get("win_wan"):
                    g["win"] = r["win_wan"]
                if r.get("buyer"):
                    g["buyer"] = r["buyer"]
        else:
            if g["tender_date"] is None or d0 < g["tender_date"]:
                g["tender_date"] = d0
                g["tender_title"] = r["title"]
            if not g["buyer"] and r.get("buyer"):
                g["buyer"] = r["buyer"]
        if typ == "range":
            if g["rng"] is None or end_d > g["rng"][0]:
                g["rng"] = (end_d, quote, r["url"])
        elif cat in ("中标公告", "成交公告"):
            if g["win_dur"] is None or days > g["win_dur"][0]:
                g["win_dur"] = (days, quote, d0)
        else:
            if g["tender_dur"] is None:
                g["tender_dur"] = (days, quote, d0)

    today_d = datetime.strptime(today, "%Y-%m-%d").date()
    rn_rows = []
    for code, g in rn_map.items():
        end_d, quote, url, basis, conf = None, "", "", "", ""
        if g["rng"]:
            end_d, quote, url = g["rng"]
            url = url or g["url"]
            basis, conf = "原文起止日期", "原文"
        elif g["win_dur"]:
            base = g["win_date"] or g["win_dur"][2]
            end_d = base + timedelta(days=g["win_dur"][0])
            quote, url = g["win_dur"][1], g["url"]
            basis, conf = "中标公告日+合同期", "推算"
        elif g["tender_dur"]:
            base = g["win_date"] or g["tender_date"] or g["tender_dur"][2]
            end_d = base + timedelta(days=g["tender_dur"][0])
            quote, url = g["tender_dur"][1], g["url"]
            basis = "中标公告日+合同期" if g["win_date"] else "招标公告日+合同期"
            conf = "推算"
        if not end_d or end_d < today_d or end_d.year > today_d.year + 8:
            continue
        rn_rows.append({
            "e": end_d.isoformat(), "l": (end_d - today_d).days,
            "b": g["buyer"], "t": g["win_title"] or g["tender_title"],
            "w": g["winner"], "a": round(g["win"], 2) if g["win"] else None,
            "s": g["sector"], "y": g["ptype"], "p": g["pinmu"],
            "k": conf, "z": basis, "q": quote, "u": url, "c": code,
        })
    rn_rows.sort(key=lambda x: (x["e"], -x["l"]))
    rn_90 = [x for x in rn_rows if x["l"] <= 90]
    rn_365 = [x for x in rn_rows if x["l"] <= 365]
    rn_months = []
    my, mm = today_d.year, today_d.month
    for _ in range(12):
        ym = f"{my:04d}-{mm:02d}"
        got = [x for x in rn_rows if x["e"][:7] == ym]
        rn_months.append({"month": f"{mm}月", "awarded": sum(1 for x in got if x["w"]),
                          "bidding": sum(1 for x in got if not x["w"])})
        mm += 1
        if mm > 12:
            mm = 1
            my += 1
    rn_sec_map = defaultdict(lambda: {"n": 0, "n90": 0, "amt": 0.0})
    for x in rn_365:
        gs = rn_sec_map[x["s"]]
        gs["n"] += 1
        if x["l"] <= 90:
            gs["n90"] += 1
        if x["a"]:
            gs["amt"] += x["a"]
    rn_sectors = [{"name": k, "n": v["n"], "n90": v["n90"], "amt": round(v["amt"], 2)}
                  for k, v in sorted(rn_sec_map.items(), key=lambda kv: -kv[1]["n"])]
    renewals_payload = {
        "kpi": {
            "n": len(rn_rows), "n90": len(rn_90), "n12": len(rn_365),
            "amt": round(sum(x["a"] or 0 for x in rn_rows), 2),
            "amt12": round(sum(x["a"] or 0 for x in rn_365), 2),
            "buyers": len({x["b"] for x in rn_rows if x["b"]}),
            "range_share": round(sum(1 for x in rn_rows if x["k"] == "原文") / len(rn_rows) * 100, 1) if rn_rows else 0,
        },
        "months": rn_months, "sectors": rn_sectors, "rows": rn_rows,
    }

    # ============================================================
    # New view 5: 供应商竞争集中度 (market concentration by pinmu)
    # ============================================================
    conc_sup = defaultdict(lambda: defaultdict(float))
    conc_cnt = Counter()
    global_sup = defaultdict(float)
    conc_skip = re.compile(r"(详见|见附件|结果公告附件|中标结果汇总表)")
    for r in rows:
        if r["category"] not in ("中标公告", "成交公告"):
            continue
        w = (r.get("winner") or "").strip()
        v = r.get("win_wan")
        sp = r["sub_pinmu"]
        if not w or w in ("-", "—", "无") or conc_skip.search(w) or not v or v <= 0 or sp == "未分类":
            continue
        conc_sup[sp][w] += v
        conc_cnt[sp] += 1
        global_sup[w] += v

    conc_board = []
    for sp, d in conc_sup.items():
        n = conc_cnt[sp]
        if n < 20:
            continue
        vals = sorted(d.values(), reverse=True)
        total = sum(vals)
        if total <= 0:
            continue
        cr4 = sum(vals[:4]) / total * 100
        cr10 = sum(vals[:10]) / total * 100
        hhi = sum((v / total * 100) ** 2 for v in vals)
        top1_w, top1_amt = max(d.items(), key=lambda kv: kv[1])
        tier = "高度集中" if cr4 >= 75 else ("较集中" if cr4 >= 50 else ("中度" if cr4 >= 40 else "分散"))
        conc_board.append({
            "name": sp, "n": n, "amt": round(total, 2), "suppliers": len(d),
            "cr4": round(cr4, 1), "cr10": round(cr10, 1), "hhi": round(hhi),
            "top1": top1_w, "top1_share": round(top1_amt / total * 100, 1),
            "top1_amt": round(top1_amt, 2), "tier": tier,
            "top4": [{"name": k, "share": round(v / total * 100, 1), "amt": round(v, 2)}
                     for k, v in sorted(d.items(), key=lambda kv: -kv[1])[:4]],
        })
    conc_board.sort(key=lambda x: -x["amt"])
    gv = sorted(global_sup.values(), reverse=True)
    gs = sum(gv)
    g_cr4 = round(sum(gv[:4]) / gs * 100, 1) if gs else 0
    g_cr10 = round(sum(gv[:10]) / gs * 100, 1) if gs else 0
    g_hhi = round(sum((v / gs * 100) ** 2 for v in gv)) if gs else 0
    conc_dist = [
        {"bucket": label, "count": sum(1 for x in conc_board if lo <= x["cr4"] < hi)}
        for lo, hi, label in ((0, 25, "<25%"), (25, 40, "25-40%"), (40, 50, "40-50%"),
                              (50, 65, "50-65%"), (65, 75, "65-75%"), (75, 100.01, "≥75%"))
    ]
    concentration_payload = {
        "kpi": {
            "pinmu_n": len(conc_board),
            "high_n": sum(1 for x in conc_board if x["cr4"] >= 75),
            "low_n": sum(1 for x in conc_board if x["cr4"] < 40),
            "avg_suppliers": round(sum(x["suppliers"] for x in conc_board) / len(conc_board), 1) if conc_board else 0,
            "market_cr4": g_cr4, "market_cr10": g_cr10, "market_hhi": g_hhi,
            "suppliers": len(gv), "amt": round(gs, 2),
        },
        "dist": conc_dist,
        "high": sorted([x for x in conc_board if x["cr4"] >= 75], key=lambda x: -x["cr4"])[:12],
        "contested": sorted(conc_board, key=lambda x: -x["suppliers"])[:12],
        "board": conc_board,
    }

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
    ss_buyer_cnt = Counter(r["buyer"] for r in ss_rows if r.get("buyer") and is_valid_buyer(r["buyer"]))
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
        "fail_reasons": fail_reason_payload,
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
        "lifecycle": [{k: v for k, v in x.items() if k != "events"} for x in lifecycle],
        "companies": companies,
        "ledger": ledger,
        "savings": savings_payload,
        "thresholds": thresholds_payload,
        "agency_board": ag_board,
        "agency_kpi": agency_kpi,
        "renewals": renewals_payload,
        "concentration": concentration_payload,
        "rhythm": rhythm_payload,
        "price_trend": price_trend_payload,
        "retender": retender_payload,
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
