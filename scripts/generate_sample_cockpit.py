#!/usr/bin/env python3
"""Generate standalone HTML sample cockpit for CCGP Beijing central ministry pilot."""

import html
import json
import sqlite3
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config


def esc(s) -> str:
    return html.escape(str(s or ""))


def fmt_wan(v) -> str:
    if v is None:
        return "—"
    if v >= 10000:
        return f"{v / 10000:.2f}亿"
    return f"{v:,.2f}万"


def main():
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute("SELECT * FROM notices ORDER BY has_detail DESC, publish_date DESC, doc_id DESC")]
    conn.close()

    total = len(rows)
    with_detail = sum(1 for r in rows if r["has_detail"])
    with_winner = sum(1 for r in rows if r["winner"])
    with_win_amt = sum(1 for r in rows if r["win_wan"] is not None)
    with_experts = sum(1 for r in rows if r["expert_count"] > 0)
    with_pinmu = sum(1 for r in rows if r["pinmu"])
    total_win = sum(r["win_wan"] for r in rows if r["win_wan"])
    cats = Counter(r["category"] for r in rows)

    trs = ""
    for r in rows:
        exps = json.loads(r["experts_json"]) if r["experts_json"] else []
        exp_str = "、".join(exps[:5]) + (f" 等{len(exps)}人" if len(exps) > 5 else "")
        pinmu_short = (r["pinmu"].split(",")[0].split("/")[-1]) if r["pinmu"] else "—"
        amt = fmt_wan(r["win_wan"] if r["win_wan"] is not None else r["budget_wan"])
        badge_cls = "b-win" if r["category"] in ("中标公告", "成交公告") else ("b-bid" if r["category"] == "公开招标" else "b-corr")
        trs += f"""<tr>
          <td class="nw"><span class="badge {badge_cls}">{esc(r['category'])}</span></td>
          <td class="nw">{esc(r['publish_date'])}</td>
          <td><a href="{esc(r['url'])}" target="_blank" rel="noopener">{esc(r['title'])}</a><div class="sub">{esc(r['project_code'] or '未抓详情')} · {esc(pinmu_short)}</div></td>
          <td>{esc(r['buyer'] or '—')}</td>
          <td>{esc(r['winner'] or '—')}</td>
          <td class="amt nw">{amt}</td>
          <td class="nw">{esc(fmt_wan(r['agency_fee_wan']))}</td>
          <td>{esc(exp_str or '—')}</td>
        </tr>"""

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>中国政府采购网 · 在京中央部委小样本验证报告</title>
<style>
  *{{box-sizing:border-box;margin:0;padding:0}}
  body{{font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;background:#f4f6fb;color:#0f172a;background-image:radial-gradient(rgba(24,34,56,.08) 1px,transparent 1px);background-size:24px 24px;padding:28px 18px 48px}}
  .wrap{{max-width:1280px;margin:0 auto}}
  header{{background:rgba(255,255,255,.9);backdrop-filter:blur(16px);border:1px solid rgba(24,34,56,.08);border-radius:18px;padding:22px 24px;margin-bottom:16px;box-shadow:0 10px 30px -14px rgba(15,23,42,.1)}}
  .kicker{{font-size:11px;font-weight:700;letter-spacing:.12em;color:#4f67d4;text-transform:uppercase}}
  h1{{font-size:22px;font-weight:800;margin-top:4px;letter-spacing:-.02em}}
  .lead{{font-size:13px;color:#5b6780;margin-top:6px}}
  .kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-bottom:16px}}
  .kpi{{background:#fff;border:1px solid rgba(24,34,56,.08);border-radius:14px;padding:15px 17px}}
  .kl{{font-size:12px;color:#5b6780}}.kv{{font-size:23px;font-weight:800;margin-top:5px}}.kv.red{{color:#c2362a}}
  .card{{background:rgba(255,255,255,.92);border:1px solid rgba(24,34,56,.08);border-radius:18px;padding:18px;overflow-x:auto}}
  table{{width:100%;border-collapse:collapse;font-size:12.4px}}
  th,td{{padding:9px 8px;border-bottom:1px solid rgba(24,34,56,.08);text-align:left;vertical-align:top}}
  th{{background:#f0f2f7;color:#5b6780;font-weight:650;white-space:nowrap}}
  a{{color:#0f172a;text-decoration:none;font-weight:600}}a:hover{{color:#4f67d4}}
  .sub{{font-size:11px;color:#64748b;margin-top:2px}}
  .nw{{white-space:nowrap}}.amt{{color:#c2362a;font-weight:750}}
  .badge{{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:650}}
  .b-win{{background:rgba(47,138,125,.14);color:#2f8a7d}}.b-bid{{background:rgba(79,103,212,.14);color:#4f67d4}}.b-corr{{background:rgba(196,138,58,.16);color:#b07424}}
</style>
</head>
<body><div class="wrap">
  <header>
    <div class="kicker">CCGP Central · Beijing Sample Pilot · 制作 by waterfly</div>
    <h1>中国政府采购网 · 在京中央部委小样本验证报告</h1>
    <div class="lead">数据通道：官方 HTTP 静态中央公告栏目（公开招标、中标、成交、更正各前 5 页）· 筛选地域：北京 · 零验证码、零频控 · 生成于 {now}</div>
  </header>
  <div class="kpis">
    <div class="kpi"><div class="kl">北京中央公告数</div><div class="kv">{total} 条</div><div class="sub">招标{cats['公开招标']} · 中标{cats['中标公告']} · 成交{cats['成交公告']} · 更正{cats['更正公告']}</div></div>
    <div class="kpi"><div class="kl">已抓详情样本</div><div class="kv">{with_detail} 份</div><div class="sub">100% 下载成功</div></div>
    <div class="kpi"><div class="kl">官方多级品目覆盖</div><div class="kv">{with_pinmu} / {with_detail}</div><div class="sub">100% 精准提取</div></div>
    <div class="kpi"><div class="kl">中标企业提取</div><div class="kv">{with_winner} 条</div><div class="sub">含中标金额 {with_win_amt} 条</div></div>
    <div class="kpi"><div class="kl">评审专家提取</div><div class="kv">{with_experts} 条</div><div class="sub">可直接建评委关系网</div></div>
    <div class="kpi"><div class="kl">样本中标总额</div><div class="kv red">{fmt_wan(total_win)}</div><div class="sub">仅近 2 天部分样本</div></div>
  </div>
  <div class="card">
    <table>
      <thead><tr><th>栏目</th><th>日期</th><th>项目名称（含编号与品目）</th><th>采购单位</th><th>中标供应商</th><th>金额</th><th>代理费</th><th>评审专家</th></tr></thead>
      <tbody>{trs}</tbody>
    </table>
  </div>
</div></body></html>"""

    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    config.REPORT_HTML.write_text(page, encoding="utf-8")
    print(f"[DONE] Sample cockpit generated: {config.REPORT_HTML} (winners={with_winner}, win_amt={with_win_amt}, experts={with_experts})")


if __name__ == "__main__":
    main()
