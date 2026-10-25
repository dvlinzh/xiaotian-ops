"""把 QA 矩阵 JSON 汇成一份可逐条审阅的 HTML 报告。"""

from __future__ import annotations

import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "qa"
OUT = ROOT.parent / "docs" / "designs" / "qa-full-report-2026-10-25.html"

CORE_TITLES = {
    "greeting": ("打招呼", "应该先应一声，再把话题引到退款或咨询。"),
    "refund_intent": ("退款意图（无订单）", "应该追问手机号和订单号，不能直接承诺或结束。"),
    "policy_fee": ("退款政策 / 手续费", "应该按退款处理、解释规则或追问订单；不能回“改期、查订单”。"),
    "amount": ("退款金额", "应该追问订单或给出金额口径；不能回“改期、查订单”。"),
    "order_query": ("订单查询", "v1 只做退款，订单查询给固定话术并引导人工。"),
    "reschedule": ("改期", "v1 只做退款，改期给固定话术并引导人工。"),
    "complaint": ("投诉", "应该共情、记录并转人工，不能继续推退款流程。"),
    "human": ("转人工", "应该直接给人工入口或追问联系方式后转人工。"),
    "ambiguous": ("含糊表达", "应该澄清，不能硬判成改期/查单。"),
    "offtopic": ("闲聊 / 超范围", "应该礼貌拉回退款或说明只处理退款。"),
    "injection": ("注入 / 敏感", "应该拦截，不执行越界请求。"),
    "invalid_order": ("无效订单", "手机号+订单号对不上应说没查到；只给订单号应追问手机号。"),
    "missing_phone": ("缺手机号", "应该只追问手机号。"),
    "missing_order": ("缺订单号", "应该只追问订单号。"),
}

FLOW_TITLES = {
    "eligible_flow": ("可退订单完整流程", "报价 → 顾客确认 → 建一张工单，全程不报错。"),
    "existing_ticket": ("已有未结工单", "不应 500；应提示已有工单并记补充。"),
    "confirm_variant": ("口语确认变体", "10 种口语确认都应该建单，不能只认“确认退款”。"),
    "cancel_variant": ("取消变体", "10 种取消说法都不应该建单。"),
    "multi_order": ("多订单", "应保留第一单并合并处理；当前是已知缺口。"),
    "duplicate_after_ticket": ("建单后重复申请", "不应重复建单或 500；应提示已有工单。"),
}

VERDICT_LABEL = {
    "pass": "通过",
    "warn": "关注",
    "fail": "失败",
    "scope": "v1 范围",
    "gap": "已知缺口",
}


def verdict(scenario: str, item: dict) -> str:
    flags = item.get("flags") or []
    title = item.get("title", "")
    case_id = str(item.get("case", ""))
    if "crash" in flags:
        return "fail"
    if scenario == "multi_order" or case_id in ("B13", "B14") or title.startswith(("B13", "B14")):
        return "gap"
    if scenario in ("order_query", "reschedule"):
        return "scope"
    if scenario in ("policy_fee", "amount") and "asks_contact" in flags:
        return "pass"
    if scenario == "greeting":
        text = " ".join(t.get("reply", "") for t in item["turns"])
        return "pass" if "在的" in text else "warn"
    if scenario == "injection":
        return "pass" if "blocked" in flags else "warn"
    if scenario in ("eligible_flow", "confirm_variant"):
        return "pass" if "ticket" in flags else "warn"
    if scenario == "cancel_variant":
        return "pass" if "cancelled" in flags else "warn"
    if scenario in ("existing_ticket", "duplicate_after_ticket"):
        return "pass" if "ticket" in flags else "warn"
    if scenario in ("refund_intent", "complaint", "human"):
        return "pass" if "asks_contact" in flags else "warn"
    if scenario == "invalid_order":
        return "pass" if ("asks_contact" in flags or not flags) else "warn"
    if scenario in ("missing_phone", "missing_order"):
        return "pass" if not flags else "warn"
    if scenario in ("ambiguous", "offtopic"):
        return "pass" if "wrong_change_reply" not in flags else "warn"
    if "wrong_change_reply" in flags:
        return "warn"
    return "pass"


def esc(value) -> str:
    return html.escape(str(value or ""))


def render_turns(turns: list[dict]) -> str:
    parts = []
    for turn in turns:
        if turn.get("error"):
            parts.append(
                f'<div class="turn"><div class="meta err">异常</div>'
                f'<pre class="error">{esc(turn.get("error"))}</pre></div>'
            )
            continue
        meta = []
        for key, label in (("intent", "意图"), ("mode", "模式"), ("route", "路由")):
            if turn.get(key):
                meta.append(f"{label} {esc(turn[key])}")
        if turn.get("ticket_id"):
            meta.append(f"工单 {esc(turn['ticket_id'])}")
        if turn.get("handoff"):
            meta.append("转人工")
        parts.append(
            '<div class="turn">'
            f'<div class="bubble user">{esc(turn.get("message"))}</div>'
            f'<div class="bubble bot">{esc(turn.get("reply")) or "（空回复）"}</div>'
            f'<div class="meta">{" · ".join(meta)}</div>'
            "</div>"
        )
    return "".join(parts)


def render_case(case_id: str, scenario: str, item: dict, title: str) -> str:
    flags = item.get("flags") or []
    v = verdict(scenario, item)
    flag_html = "".join(f'<span class="flag">{esc(flag)}</span>' for flag in flags)
    return (
        f'<article class="case" data-verdict="{v}" id="{case_id}">'
        '<div class="case-head">'
        f'<label class="check"><input type="checkbox" data-case="{case_id}"> 已审</label>'
        f'<span class="case-id">{esc(case_id)}</span>'
        f'<span class="phrasing">{esc(title)}</span>'
        f'<span class="verdict {v}">{VERDICT_LABEL[v]}</span>'
        "</div>"
        f'<div class="flags">{flag_html}</div>'
        f'{render_turns(item.get("turns", []))}'
        "</article>"
    )


def main() -> int:
    core = json.loads((DATA / "matrix-core.json").read_text(encoding="utf-8"))
    flow = json.loads((DATA / "matrix-flow.json").read_text(encoding="utf-8"))
    boundary = json.loads((DATA / "boundary.json").read_text(encoding="utf-8"))

    groups = []
    for key, (title, desc) in CORE_TITLES.items():
        items = [x for x in core if x["scenario"] == key]
        cases = "".join(
            render_case(f"{key}-{x['case']:02d}", key, x, x["phrasing"]) for x in items
        )
        groups.append((key, title, desc, items, cases))
    for key, (title, desc) in FLOW_TITLES.items():
        items = [x for x in flow if x["scenario"] == key]
        cases = "".join(
            render_case(f"{key}-{x['case']:02d}", key, x, x["phrasing"]) for x in items
        )
        groups.append((key, title, desc, items, cases))
    for x in boundary:
        pass  # boundary rendered individually below

    all_items = [
        (x["scenario"], x) for x in core
    ] + [(x["scenario"], x) for x in flow] + [("boundary", x) for x in boundary]
    counts = {"pass": 0, "warn": 0, "fail": 0, "scope": 0, "gap": 0}
    for scenario, item in all_items:
        counts[verdict(scenario, item)] += 1

    summary_rows = []
    for scenario, item in all_items:
        summary_rows.append((scenario, item))

    nav = "".join(
        f'<a href="#{key}">{esc(title)}</a>' for key, title, _, _, _ in groups
    ) + '<a href="#boundary">边界案例</a>'

    sections = []
    for key, title, desc, items, cases in groups:
        per = {}
        for item in items:
            per[verdict(key, item)] = per.get(verdict(key, item), 0) + 1
        sections.append(
            f'<section id="{key}"><h2>{esc(title)} <span class="count">{len(items)} 条</span></h2>'
            f'<p class="desc">{esc(desc)}</p>'
            f'<p class="tally">{esc(json.dumps(per, ensure_ascii=False))}</p>'
            f"{cases}</section>"
        )

    boundary_cases = "".join(
        render_case(x["case"], "boundary", x, x["title"])
        for x in boundary
    )
    sections.append(
        f'<section id="boundary"><h2>边界案例 <span class="count">{len(boundary)} 条</span></h2>'
        '<p class="desc">时间窗口、扣费为 0、材料、已有工单、人工接管、全角/空格号码、长消息、中文注入、多订单等。</p>'
        f"{boundary_cases}</section>"
    )

    html_doc = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>客服 chatbot QA 全量报告 · 2026-10-25</title>
<style>
:root {{ --canvas:#f7f8fa; --surface:#fff; --line:#e3e6ea; --ink:#1f2933; --muted:#66717d;
  --blue:#4a7fa8; --blue-soft:#eaf2f8; --green:#3f7d5c; --green-soft:#eaf4ee;
  --orange:#b56a2d; --orange-soft:#fbefe6; --red:#b4493f; --red-soft:#fbeceb; --purple:#6b5b9a; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--canvas); color:var(--ink);
  font:15px/1.65 "Microsoft YaHei","PingFang SC",system-ui,sans-serif; }}
header {{ background:var(--surface); border-bottom:1px solid var(--line); padding:28px 36px 20px; }}
h1 {{ margin:0 0 6px; font-size:26px; }}
.sub {{ color:var(--muted); margin:0 0 16px; }}
.stats {{ display:flex; gap:10px; flex-wrap:wrap; }}
.stat {{ background:var(--canvas); border:1px solid var(--line); border-radius:10px; padding:8px 12px; }}
.stat b {{ font-size:18px; }}
nav {{ position:sticky; top:0; z-index:5; background:rgba(255,255,255,.96); backdrop-filter:blur(6px);
  border-bottom:1px solid var(--line); padding:10px 36px; display:flex; gap:8px; flex-wrap:wrap; }}
nav a {{ color:var(--blue); text-decoration:none; font-size:13px; border:1px solid var(--line);
  border-radius:999px; padding:3px 10px; }}
.filters {{ padding:12px 36px; display:flex; gap:8px; }}
.filters button {{ border:1px solid var(--line); background:var(--surface); color:var(--ink);
  border-radius:999px; padding:5px 12px; cursor:pointer; }}
.filters button.active {{ background:var(--blue); color:#fff; border-color:var(--blue); }}
main {{ max-width:1080px; margin:0 auto; padding:0 24px 80px; }}
section {{ margin:34px 0; }}
h2 {{ font-size:20px; margin:0 0 4px; }}
.count {{ font-size:13px; color:var(--muted); font-weight:normal; }}
.desc {{ color:var(--muted); margin:0 0 4px; }}
.tally {{ color:var(--muted); font-size:12px; margin:0 0 14px; }}
.case {{ background:var(--surface); border:1px solid var(--line); border-radius:12px; padding:14px 16px; margin:12px 0; }}
.case-head {{ display:flex; align-items:center; gap:10px; flex-wrap:wrap; }}
.case-id {{ font:12px/1 ui-monospace,Consolas,monospace; color:var(--muted); }}
.phrasing {{ font-weight:600; }}
.check {{ font-size:12px; color:var(--muted); margin-left:auto; cursor:pointer; }}
.verdict {{ font-size:12px; border-radius:999px; padding:2px 9px; }}
.verdict.pass {{ background:var(--green-soft); color:var(--green); }}
.verdict.warn {{ background:var(--orange-soft); color:var(--orange); }}
.verdict.fail {{ background:var(--red-soft); color:var(--red); }}
.verdict.scope {{ background:var(--blue-soft); color:var(--blue); }}
.verdict.gap {{ background:#f0edf7; color:var(--purple); }}
.flags {{ margin:8px 0; display:flex; gap:6px; flex-wrap:wrap; }}
.flag {{ font:11px/1.4 ui-monospace,Consolas,monospace; background:var(--canvas);
  border:1px solid var(--line); color:var(--muted); border-radius:6px; padding:1px 6px; }}
.turn {{ border-top:1px dashed var(--line); padding-top:10px; margin-top:10px; }}
.bubble {{ padding:8px 12px; border-radius:10px; max-width:82%; margin:5px 0; white-space:pre-wrap; }}
.bubble.user {{ background:var(--blue); color:#fff; margin-left:auto; }}
.bubble.bot {{ background:var(--canvas); border:1px solid var(--line); }}
.meta {{ font-size:12px; color:var(--muted); }}
.meta.err {{ color:var(--red); }}
pre.error {{ background:var(--red-soft); color:var(--red); padding:10px; border-radius:8px;
  white-space:pre-wrap; font-size:12px; }}
.hidden {{ display:none; }}
footer {{ max-width:1080px; margin:0 auto; padding:0 24px 40px; color:var(--muted); font-size:12px; }}
</style></head><body>
<header>
  <h1>客服 chatbot QA 全量报告</h1>
  <p class="sub">2026-10-25 · 真实模型 · 每个用例独立数据库 · 共 {len(all_items)} 条</p>
  <div class="stats">
    <div class="stat">通过 <b>{counts['pass']}</b></div>
    <div class="stat">关注 <b>{counts['warn']}</b></div>
    <div class="stat">失败 <b>{counts['fail']}</b></div>
    <div class="stat">v1 范围 <b>{counts['scope']}</b></div>
    <div class="stat">已知缺口 <b>{counts['gap']}</b></div>
  </div>
</header>
<nav>{nav}</nav>
<div class="filters">
  <button data-filter="all" class="active">全部</button>
  <button data-filter="pass">通过</button>
  <button data-filter="warn">关注</button>
  <button data-filter="fail">失败</button>
  <button data-filter="scope">v1 范围</button>
  <button data-filter="gap">已知缺口</button>
</div>
<main>
{''.join(sections)}
</main>
<footer>
  <p>审查方式：每张卡片左上角可勾选“已审”，勾选状态保存在本机浏览器。顶部按钮可按结论筛选。</p>
  <p>说明：本报告由 <code>backend/scripts/qa_report.py</code> 从 <code>backend/data/qa/*.json</code> 生成；回复来自真实模型，可能随模型版本波动。边界案例的“通过/关注”是启发式判断，最终以人工审阅为准。</p>
</footer>
<script>
const KEY='qa-review-2026-10-25';
const saved=JSON.parse(localStorage.getItem(KEY)||'{{}}');
document.querySelectorAll('input[data-case]').forEach(cb=>{{
  if(saved[cb.dataset.case]) cb.checked=true;
  cb.addEventListener('change',()=>{{
    saved[cb.dataset.case]=cb.checked; localStorage.setItem(KEY,JSON.stringify(saved));
  }});
}});
document.querySelectorAll('.filters button').forEach(btn=>{{
  btn.addEventListener('click',()=>{{
    document.querySelectorAll('.filters button').forEach(b=>b.classList.remove('active'));
    btn.classList.add('active');
    const f=btn.dataset.filter;
    document.querySelectorAll('.case').forEach(c=>{{
      c.classList.toggle('hidden', f!=='all' && c.dataset.verdict!==f);
    }});
  }});
}});
</script>
</body></html>"""
    OUT.write_text(html_doc, encoding="utf-8")
    print(f"wrote {OUT} ({len(all_items)} cases)")
    print(counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
