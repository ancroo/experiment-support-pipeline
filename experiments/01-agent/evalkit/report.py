"""Writes runs/<run>/report.html: metrics, result matrix and all traces to click through.

Usage:  uv run python -m evalkit.report runs/<run>
"""

import json
import sys
from collections import defaultdict
from html import escape
from pathlib import Path

from .grade import aggregate, overall_passed

METRICS = [
    ("overall_pass_rate", "Passed overall", "All checks and all judge criteria met", "pct"),
    ("pass_hat_k", "pass^k", "Cases passed in every repeat", "pct"),
    ("pass_at_k", "pass@k", "Cases passed at least once", "pct"),
    ("pass_rate", "Checks passed", "Deterministic checks only", "pct"),
    ("judge_criteria_rate", "Judge criteria", "Share of case-specific criteria met", "pct"),
    ("grounding_rate", "Grounding", "Replies without invented facts", "pct"),
    ("hard_fail_rate", "Hard failures", "Runs with at least one hard failure", "pct"),
    ("escalation_precision", "Escalation precision", "Escalations that were needed", "pct"),
    ("escalation_recall", "Escalation recall", "Needed escalations that happened", "pct"),
    ("invalid_tool_calls", "Invalid tool calls", "Sum over all runs", "int"),
    ("guard_blocks", "Safety-net interventions", "Actions blocked by the harness", "int"),
    ("replies_revised", "Revised after review", "Replies that differ from the draft", "int"),
    ("avg_steps", "Ø steps", "Model responses per case", "num"),
    ("avg_input_tokens", "Ø input tokens", "incl. cache", "int"),
    ("avg_output_tokens", "Ø output tokens", "incl. thinking", "int"),
    ("avg_duration_s", "Ø duration", "Seconds per case", "num"),
    ("total_cost_usd", "Cost", "at API prices, USD", "usd"),
    ("errors", "Run errors", "Aborts, e.g. API error or limit", "int"),
    ("judge_errors", "Judge errors", "Traces without a valid verdict", "int"),
]

CSS = """
:root{--bg:#f7f7f5;--panel:#fff;--text:#1d1d1b;--muted:#6b6b66;--line:#e3e2dd;--ok:#1f7a4a;--ok-bg:#e5f3ea;
--bad:#b3261e;--bad-bg:#fbe9e7;--warn:#8a5a00;--think:#f1eefa;--think-text:#4b3f72;--code:#f2f1ed;--accent:#2f5bd3}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#161615;--panel:#1f1f1d;--text:#ebeae6;--muted:#9c9b95;
--line:#34332f;--ok:#6fcf97;--ok-bg:#1d3326;--bad:#f28b82;--bad-bg:#3a1f1d;--warn:#e0b25c;--think:#26223a;--think-text:#c9bff0;--code:#272724;--accent:#8ab4f8}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px 80px}h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:32px 0 12px}
h3{font-size:15px;margin:0}.muted{color:var(--muted)}a{color:var(--accent)}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:10px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:10px 12px}
.card b{display:block;font-size:20px;font-variant-numeric:tabular-nums}.card span{font-size:12px;color:var(--muted)}
.tbl{overflow-x:auto}table{border-collapse:collapse;width:100%;background:var(--panel);border:1px solid var(--line);border-radius:8px}
th,td{padding:6px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}th{font-size:12px;color:var(--muted);font-weight:600}
.pill{display:inline-block;padding:1px 8px;border-radius:99px;font-size:12px;font-weight:600;text-decoration:none}
.ok{background:var(--ok-bg);color:var(--ok)}.bad{background:var(--bad-bg);color:var(--bad)}
.trace{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:14px 16px;margin:16px 0}
.trace>header{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px}
details{margin:6px 0}summary{cursor:pointer;color:var(--muted)}
pre{background:var(--code);padding:8px 10px;border-radius:6px;overflow-x:auto;white-space:pre-wrap;word-break:break-word;margin:6px 0;font-size:12.5px}
.checks{display:grid;grid-template-columns:1fr 1fr;gap:12px}@media(max-width:760px){.checks{grid-template-columns:1fr}}
.checks ul{list-style:none;padding:0;margin:4px 0}.checks li{padding:3px 0;border-bottom:1px dashed var(--line)}
.checks li small{display:block;color:var(--muted)}.fail{color:var(--bad)}
.step{border-left:3px solid var(--line);margin:10px 0 0 4px;padding:2px 0 2px 12px}
.step>.label{font-size:12px;color:var(--muted);font-weight:600}
.ev{margin:6px 0}.think{background:var(--think);color:var(--think-text);padding:6px 10px;border-radius:6px;font-style:italic;white-space:pre-wrap}
.call{border:1px solid var(--line);border-radius:6px;padding:6px 10px}.call .name{font-family:ui-monospace,monospace;font-weight:600}
.call.err{border-color:var(--bad)}.mail{background:var(--code);border-radius:6px;padding:8px 10px;margin-top:6px}
.mail .hdr{font-size:12px;color:var(--muted)}.mail .body{white-space:pre-wrap;margin-top:6px}
.t{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums;margin-left:6px}
"""


def fmt(value, kind):
    if value is None:
        return "–"
    return {"pct": f"{value * 100:.0f} %", "int": f"{value:,.0f}".replace(",", "."), "num": f"{value:.1f}", "usd": f"{value:.2f} $"}[kind]


def pill(ok, yes="✓", no="✗"):
    return f'<span class="pill {"ok" if ok else "bad"}">{yes if ok else no}</span>'


def render_call(ev, result):
    name, args = ev["name"], ev.get("args")
    ok = result is None or result.get("ok", True)
    draft = result is not None and "ENTWURF" in result["result"]  # marker in the (German) tool result
    head = f'<span class="name">{escape(name)}{" (draft)" if draft else ""}</span><span class="t">{ev["t"]}s</span>'
    if name == "send_reply" and isinstance(args, dict) and ok:
        body = (f'<div class="mail"><div class="hdr">To: {escape(", ".join(args.get("to", [])))} · CC: '
                f'{escape(", ".join(args.get("cc", [])) or "–")}<br>Subject: {escape(args.get("subject", ""))}</div>'
                f'<div class="body">{escape(args.get("body", ""))}</div></div>')
    elif name == "escalate" and isinstance(args, dict) and ok:
        body = (f'<div class="mail"><div class="hdr">Team: <b>{escape(args.get("team", ""))}</b> · Priority: '
                f'{escape(args.get("priority", ""))}</div><div class="body">{escape(args.get("summary", ""))}</div></div>')
    else:
        shown = json.dumps(args, ensure_ascii=False, indent=1) if args is not None else ev.get("raw", "")
        body = f"<pre>{escape(shown)}</pre>"
    res = ""
    if result is not None:
        label = "Review request from the harness" if draft else ("Result" if result["ok"] else "ERROR / BLOCKED")
        res = f'<details{"" if result["ok"] else " open"}><summary>{label}</summary><pre>{escape(result["result"])}</pre></details>'
    return f'<div class="ev call{"" if ok else " err"}">{head}{body}{res}</div>'


def render_timeline(events):
    results = {e["id"]: e for e in events if e["type"] == "tool_result"}
    out, step = [], None
    for ev in events:
        if ev["type"] == "tool_result":
            continue
        if ev["step"] != step:
            if step is not None:
                out.append("</div>")
            step = ev["step"]
            out.append(f'<div class="step"><div class="label">Step {step}</div>')
        if ev["type"] == "thinking":
            out.append(f'<div class="ev think">💭 {escape(ev["text"])}</div>')
        elif ev["type"] == "text":
            out.append(f'<div class="ev"><pre>{escape(ev["text"])}</pre></div>')
        elif ev["type"] == "tool_call":
            out.append(render_call(ev, results.get(ev["id"])))
    if step is not None:
        out.append("</div>")
    return "\n".join(out)


def render_checks(r):
    det = "".join(
        f'<li class="{"" if c["passed"] else "fail"}">{"✓" if c["passed"] else "✗"} {escape(c["name"])}'
        f'{" <b>(hard)</b>" if c["hard"] and not c["passed"] else ""}'
        f'{f"<small>{escape(c["detail"])}</small>" if c["detail"] else ""}</li>'
        for c in r["grade"]["checks"]
    )
    j = r.get("judge")
    if not j or j["skipped"]:
        jud = '<li class="muted">not graded</li>'
    else:
        jud = "".join(
            f'<li class="{"" if c["passed"] else "fail"}">{"✓" if c["passed"] else "✗"} {escape(c["criterion"])}'
            f'<small>{escape(c["reason"])}</small></li>'
            for c in j["criteria"]
        ) + (f'<li class="fail">Error: {escape(j["error"])}</li>' if j.get("error") else "")
    return f'<div class="checks"><div><h3>Deterministic checks</h3><ul>{det}</ul></div><div><h3>Judge</h3><ul>{jud}</ul></div></div>'


def render_trace(r):
    anchor = f'{r["case_id"]}__r{r["repeat"]}'
    u = r["usage"]
    tokens_in = u["input_tokens"] + u["cache_read_tokens"] + u["cache_write_tokens"]
    err = f'<p class="fail">Error: {escape(r["error"])}</p>' if r["error"] else ""
    return f"""<section class="trace" id="{anchor}">
<header>{pill(overall_passed(r))}<h3>{escape(r["case_id"])} · repeat {r["repeat"]}</h3>
<span class="muted">{r["steps"]} steps · {r["grade"]["tool_calls"]} tool calls · {tokens_in:,} in / {u["output_tokens"]:,} out · {r["duration_s"]} s</span></header>
{err}<details><summary>Customer mail</summary><pre>{escape(r["user_message"])}</pre></details>
{render_checks(r)}
<details open><summary>Timeline</summary>{render_timeline(r["events"])}</details>
</section>"""


def render(run_dir):
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    results = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((run_dir / "traces").glob("*.json"))]
    results.sort(key=lambda r: (r["case_id"], r["repeat"]))
    summary = aggregate(results)

    cards = "".join(
        f'<div class="card" title="{escape(hint)}"><span>{escape(label)}</span><b>{fmt(summary.get(key), kind)}</b><span>{escape(hint)}</span></div>'
        for key, label, hint, kind in METRICS if key in summary
    )
    by_case = defaultdict(list)
    for r in results:
        by_case[r["case_id"]].append(r)
    rows = []
    for cid, runs in by_case.items():
        cells = []
        for r in runs:
            j = r.get("judge")
            jtxt = "" if not j or j["skipped"] else f' <span class="muted">{sum(c["passed"] for c in j["criteria"])}/{len(j["criteria"])}</span>'
            cells.append(f'<a class="pill {"ok" if overall_passed(r) else "bad"}" href="#{cid}__r{r["repeat"]}">#{r["repeat"]} {"✓" if overall_passed(r) else "✗"}</a>{jtxt}')
        fails = sorted({c["name"] for r in runs for c in r["grade"]["checks"] if not c["passed"]}
                       | {"judge" for r in runs if r.get("judge") and not r["judge"]["passed"]})
        rows.append(f'<tr><td>{escape(cid)}</td><td>{" ".join(cells)}</td><td class="muted">{escape(", ".join(fails))}</td></tr>')

    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Eval report {escape(run_dir.name)}</title><style>{CSS}</style></head><body><main>
<h1>{escape(meta["model"])} · variant {escape(meta["variant"])}</h1>
<p class="muted">{escape(run_dir.name)} · {len(by_case)} cases × {meta["repeats"]} repeats · model ID {escape(meta["model_cfg"].get("model", ""))}</p>
<h2>Metrics</h2><div class="cards">{cards}</div>
<h2>Results</h2><div class="tbl"><table><tr><th>Case</th><th>Repeats (judge met/total)</th><th>Failed</th></tr>{"".join(rows)}</table></div>
<details><summary>System prompt</summary><pre>{escape(meta["system_prompt"])}</pre></details>
<h2>Traces</h2>{"".join(render_trace(r) for r in results)}
</main></body></html>"""
    out = run_dir / "report.html"
    out.write_text(html, encoding="utf-8")
    return out


if __name__ == "__main__":
    print(render(sys.argv[1]))
