"""Compares several runs side by side (console + HTML).

The first run is the reference; the differences of the others are shown relative to it.

Usage:  uv run python -m evalkit.compare runs/<reference> runs/<run_b> ... [--out comparisons/name.html]
"""

import argparse
import difflib
import json
import os
from collections import Counter, defaultdict
from datetime import datetime
from html import escape
from pathlib import Path

from .cases import load_cases
from .grade import aggregate, overall_passed
from .report import CSS, METRICS, fmt, render
from .tools import ROOT

# Direction per metric: +1 higher is better, -1 lower is better, 0 neutral
DIRECTION = defaultdict(lambda: 1, {
    "hard_fail_rate": -1, "invalid_tool_calls": -1, "errors": -1, "judge_errors": -1, "guard_blocks": 0, "replies_revised": 0, "total_cost_usd": -1, "avg_duration_s": -1,
    "avg_steps": 0, "avg_input_tokens": 0, "avg_output_tokens": 0,
})

SHORT = {"lookup_customer": "lookup", "get_ticket_history": "history", "get_invoices": "invoices",
         "get_system_status": "status", "search_kb": "kb", "classify_ticket": "classify", "send_reply": "REPLY",
         "escalate": "ESC", "grant_credit": "CREDIT", "mark_spam": "SPAM"}

EXTRA_CSS = """
.cols{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:12px}
@media(max-width:900px){.cols{grid-template-columns:1fr}}
.col{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:10px 12px;min-width:0}
.col h4{margin:0 0 4px;font-size:14px}.warn{background:#fff3d6;color:var(--warn)}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]) .warn{background:#3a2e12}}
.delta{font-size:11px;margin-left:4px}.better{color:var(--ok)}.worse{color:var(--bad)}
td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.diff{font-family:ui-monospace,monospace;font-size:12px;background:var(--code);border-radius:6px;padding:8px 0;overflow-x:auto}
.diff div{padding:0 10px;white-space:pre-wrap;word-break:break-word}.diff .add{background:var(--ok-bg);color:var(--ok)}
.diff .del{background:var(--bad-bg);color:var(--bad)}.diff .hunk{color:var(--muted)}
.seq{font-family:ui-monospace,monospace;font-size:12px;margin:2px 0}
.fails{margin:6px 0;padding-left:18px}.fails li{margin:3px 0}.fails small{color:var(--muted);display:block}
.case{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:10px 14px;margin:10px 0}
.case>summary{color:var(--text);font-weight:600}
"""


def load(run_dir):
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    results = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((run_dir / "traces").glob("*.json"))]
    results.sort(key=lambda r: (r["case_id"], r["repeat"]))
    label = f"{meta['model']} · {meta['variant']}" + (" · iso" if meta.get("isolation") else "")
    return {"label": label, "dir": run_dir, "meta": meta,
            "results": results, "summary": aggregate(results)}


def sequence(r):
    steps = defaultdict(list)
    results = {e["id"]: e for e in r["events"] if e["type"] == "tool_result"}
    for e in r["events"]:
        if e["type"] == "tool_call":
            name = SHORT.get(e["name"], e["name"])
            res = results.get(e["id"])
            if res and "ENTWURF" in res["result"]:
                name = "DRAFT"
            elif res and "Gesperrt" in res["result"] or res and "Abgelehnt" in res["result"]:  # German guard messages
                name += "⛔"
            if name == "ESC" and isinstance(e.get("args"), dict):
                name += ":" + str(e["args"].get("team"))
            steps[e["step"]].append(name)
    return " → ".join(f"[{', '.join(v)}]" if len(v) > 1 else v[0] for _, v in sorted(steps.items())) or "(no tools)"


def failures(runs_of_case):
    """Failed checks and judge criteria, summed over the repeats."""
    counts, reasons = Counter(), {}
    for r in runs_of_case:
        for c in r["grade"]["checks"]:
            if not c["passed"]:
                key = f"Check: {c['name']}"
                counts[key] += 1
                reasons.setdefault(key, c["detail"])
        for c in (r.get("judge") or {}).get("criteria", []):
            if not c["passed"]:
                key = f"Judge: {c['criterion']}"
                counts[key] += 1
                reasons.setdefault(key, c["reason"])
    return [(k, n, reasons[k]) for k, n in counts.most_common()]


def delta_html(key, value, ref):
    if value is None or ref is None or value == ref:
        return ""
    d = value - ref
    direction = DIRECTION[key]
    cls = "" if direction == 0 else ("better" if d * direction > 0 else "worse")
    kind = next(k for m, _, _, k in METRICS if m == key)
    text = f"{d * 100:+.0f} pts" if kind == "pct" else (f"{d:+.2f}" if kind in ("num", "usd") else f"{d:+,.0f}".replace(",", "."))
    return f'<span class="delta {cls}">{text}</span>'


def count_pill(passed, total):
    cls = "ok" if passed == total else ("bad" if passed == 0 else "warn")
    return f'<span class="pill {cls}">{passed}/{total}</span>'


def render_diff(old, new, old_name, new_name):
    lines = difflib.unified_diff(old.splitlines(), new.splitlines(), old_name, new_name, n=1, lineterm="")
    out = []
    for line in lines:
        cls = "hunk" if line.startswith(("@@", "---", "+++")) else "add" if line.startswith("+") else "del" if line.startswith("-") else ""
        out.append(f'<div class="{cls}">{escape(line) or "&nbsp;"}</div>')
    return f'<div class="diff">{"".join(out)}</div>' if out else '<p class="muted">No difference in the system prompt.</p>'


def render_variants(runs):
    seen, out, prev = [], [], None
    for run in runs:
        name = run["meta"]["variant"]
        if name in seen:
            continue
        seen.append(name)
        info = run["meta"].get("variant_info") or {}
        changes = "".join(f"<tr><td>{escape(c['problem'])}</td><td>{escape(c['change'])}</td></tr>" for c in info.get("changes", []))
        body = [f"<h3>{escape(name)}: {escape(info.get('title', ''))}</h3>",
                f'<p class="muted">Harness: <b>{escape(info.get("harness", "?"))}</b>'
                f'{" · based on " + escape(info["based_on"]) if info.get("based_on") else ""}</p>',
                f"<p>{escape(info.get('description', '')).replace(chr(10), '<br>')}</p>"]
        if changes:
            body.append(f'<div class="tbl"><table><tr><th>Observed problem</th><th>Change</th></tr>{changes}</table></div>')
        if prev:
            body.append(f"<details><summary>System prompt diff {escape(prev['meta']['variant'])} → {escape(name)}</summary>"
                        f"{render_diff(prev['meta']['system_prompt'], run['meta']['system_prompt'], prev['meta']['variant'], name)}</details>")
        body.append(f"<details><summary>Full system prompt {escape(name)}</summary><pre>{escape(run['meta']['system_prompt'])}</pre></details>")
        out.append(f'<div class="trace">{"".join(body)}</div>')
        prev = run
    return "".join(out)


def render_html(runs, out_path):
    n = len(runs)
    cases = {c["id"]: c for c in load_cases("all")}
    links = {id(run): os.path.relpath(render(run["dir"]), out_path.parent) for run in runs}

    heads = "".join(
        f'<div class="col"><h4>{escape(run["label"])}</h4><span class="muted">'
        f'{escape(run["meta"]["model_cfg"].get("model", ""))} · {escape((run["meta"].get("variant_info") or {}).get("title", ""))}<br>'
        f'{run["summary"]["cases"]} cases × {run["meta"]["repeats"]} · <a href="{links[id(run)]}">Report</a></span></div>'
        for run in runs
    )

    ref = runs[0]["summary"]
    metric_rows = []
    for key, label, hint, kind in METRICS:
        if not any(key in run["summary"] for run in runs):
            continue
        cells = "".join(
            f'<td class="num">{fmt(run["summary"].get(key), kind)}'
            f'{delta_html(key, run["summary"].get(key), ref.get(key)) if i else ""}</td>'
            for i, run in enumerate(runs)
        )
        metric_rows.append(f'<tr><td title="{escape(hint)}">{escape(label)}<br><small class="muted">{escape(hint)}</small></td>{cells}</tr>')

    by_case = [defaultdict(list) for _ in runs]
    for i, run in enumerate(runs):
        for r in run["results"]:
            by_case[i][r["case_id"]].append(r)
    case_ids = sorted(set().union(*by_case))

    matrix = []
    for cid in case_ids:
        cells = ""
        for i in range(n):
            rs = by_case[i].get(cid, [])
            cells += f"<td>{count_pill(sum(overall_passed(r) for r in rs), len(rs)) if rs else '–'}</td>"
        title = cases.get(cid, {}).get("title", "")
        matrix.append(f'<tr><td><a href="#case-{cid}">{escape(cid)}</a><br><small class="muted">{escape(title)}</small></td>{cells}</tr>')

    details = []
    for cid in case_ids:
        case = cases.get(cid, {})
        cols = []
        for i, run in enumerate(runs):
            rs = by_case[i].get(cid, [])
            if not rs:
                cols.append('<div class="col muted">not run</div>')
                continue
            passed = sum(overall_passed(r) for r in rs)
            seqs = "".join(f'<div class="seq">#{r["repeat"]} {"✓" if overall_passed(r) else "✗"} {escape(sequence(r))}</div>' for r in rs)
            fails = failures(rs)
            fail_html = ("<ul class='fails'>" + "".join(
                f"<li>{n_}× {escape(k)}<small>{escape(reason)}</small></li>" for k, n_, reason in fails) + "</ul>") if fails else ""
            shown = next((r for r in rs if not overall_passed(r)), rs[0])
            replies = [a["args"] for a in shown["actions"] if a["tool"] == "send_reply" and a["ok"]]
            reply = (f'<div class="mail"><div class="hdr">Reply from #{shown["repeat"]} · To: {escape(", ".join(replies[-1]["to"]))}'
                     f'{" · CC: " + escape(", ".join(replies[-1]["cc"])) if replies[-1]["cc"] else ""}</div>'
                     f'<div class="body">{escape(replies[-1]["body"])}</div></div>') if replies else '<p class="muted">No reply sent.</p>'
            link = f'{links[id(run)]}#{cid}__r{shown["repeat"]}'
            cols.append(f'<div class="col"><h4>{escape(run["label"])} {count_pill(passed, len(rs))}</h4>{seqs}{fail_html}'
                        f'{reply}<p><a href="{link}">Full trace #{shown["repeat"]} →</a></p></div>')
        mail = escape(case.get("mail", {}).get("body", ""))
        details.append(
            f'<details class="case" id="case-{cid}"><summary>{escape(cid)}: {escape(case.get("title", ""))}</summary>'
            f'<p class="muted">Tests: {escape(case.get("tests", ""))}</p>'
            f'<details><summary>Customer mail</summary><pre>{mail}</pre></details>'
            f'<div class="cols" style="--n:{n}">{"".join(cols)}</div></details>'
        )

    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Eval comparison</title><style>{CSS}{EXTRA_CSS}</style></head><body><main>
<h1>Comparison: {" vs. ".join(escape(r["label"]) for r in runs)}</h1>
<p class="muted">Created {datetime.now():%Y-%m-%d %H:%M} · reference for differences: {escape(runs[0]["label"])}</p>
<div class="cols" style="--n:{n}">{heads}</div>
<h2>Metrics</h2><div class="tbl"><table><tr><th>Metric</th>{"".join(f"<th>{escape(r['label'])}</th>" for r in runs)}</tr>{"".join(metric_rows)}</table></div>
<h2>Variants (prompt + harness)</h2>{render_variants(runs)}
<h2>Result per case</h2><p class="muted">Passed repeats (checks and judge). Click a case to open the side-by-side view.</p>
<div class="tbl"><table><tr><th>Case</th>{"".join(f"<th>{escape(r['label'])}</th>" for r in runs)}</tr>{"".join(matrix)}</table></div>
<h2>Cases side by side</h2>
<p class="muted">Per run: tool sequence of every repeat, failures with reasons, and the reply of the first failed repeat (otherwise #1).</p>
{"".join(details)}
</main><script>
// click a case in the matrix: open its details
function openHash(){{const el=document.getElementById(location.hash.slice(1));if(el&&el.tagName==="DETAILS")el.open=true;}}
addEventListener("hashchange",openHash);openHash();
</script></body></html>"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return out_path


def print_console(runs):
    width = max(16, *(len(r["label"]) for r in runs))
    print(f"{'':24}" + "".join(f"{r['label']:>{width + 2}}" for r in runs))
    for key, *_ in METRICS:
        print(f"{key:24}" + "".join(f"{str(r['summary'].get(key, '–')):>{width + 2}}" for r in runs))
    print("\nPassed repeats per case:")
    table = defaultdict(dict)
    for r in runs:
        per_case = defaultdict(list)
        for x in r["results"]:
            per_case[x["case_id"]].append(overall_passed(x))
        for cid, v in per_case.items():
            table[cid][r["label"]] = f"{sum(v)}/{len(v)}"
    for cid in sorted(table):
        print(f"{cid:24}" + "".join(f"{table[cid].get(r['label'], '–'):>{width + 2}}" for r in runs))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--out", help="HTML file, default: comparisons/<timestamp>.html")
    a = ap.parse_args()
    runs = [load(d) for d in a.runs]
    print_console(runs)
    out = Path(a.out) if a.out else ROOT / "comparisons" / f"{datetime.now():%Y%m%d-%H%M%S}.html"
    print(f"\nHTML: {render_html(runs, out.resolve())}")
