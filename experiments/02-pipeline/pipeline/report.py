"""HTML report for one or more runs side by side: metrics, field accuracy, result per mail
and the full traces per mail.

  uv run python -m pipeline.report runs/<run_a> runs/<run_b> [--out reports/name.html]
"""

import argparse
import json
import os
from collections import defaultdict
from datetime import datetime
from html import escape
from pathlib import Path

import yaml

from .data import ROOT
from .grade import aggregate
from .rules import effective_match

CSS = """
:root{--bg:#f7f7f5;--panel:#fff;--text:#1d1d1b;--muted:#6b6b66;--line:#e3e2dd;--ok:#1f7a4a;--ok-bg:#e5f3ea;--bad:#b3261e;
--bad-bg:#fbe9e7;--warn:#8a5a00;--warn-bg:#fff3d6;--code:#f2f1ed;--accent:#2f5bd3}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#161615;--panel:#1f1f1d;--text:#ebeae6;--muted:#9c9b95;
--line:#34332f;--ok:#6fcf97;--ok-bg:#1d3326;--bad:#f28b82;--bad-bg:#3a1f1d;--warn:#e0b25c;--warn-bg:#3a2e12;--code:#272724;--accent:#8ab4f8}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:1200px;margin:0 auto;padding:24px 16px 80px}h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:32px 0 12px}
h3,h4{margin:0 0 6px;font-size:14px}.muted{color:var(--muted)}a{color:var(--accent)}
.tbl{overflow-x:auto}table{border-collapse:collapse;width:100%;background:var(--panel);border:1px solid var(--line)}
th,td{padding:5px 9px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}th{font-size:12px;color:var(--muted)}
td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.pill{display:inline-block;padding:0 7px;border-radius:99px;font-size:12px;font-weight:600}
.ok{background:var(--ok-bg);color:var(--ok)}.bad{background:var(--bad-bg);color:var(--bad)}.warn{background:var(--warn-bg);color:var(--warn)}
.case{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:10px 14px;margin:10px 0}
.case>summary{font-weight:600;cursor:pointer}details{margin:6px 0}summary{cursor:pointer}
.cols{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:12px}@media(max-width:900px){.cols{grid-template-columns:1fr}}
.col{border:1px solid var(--line);border-radius:8px;padding:8px 10px;min-width:0}
pre{background:var(--code);padding:8px 10px;border-radius:6px;white-space:pre-wrap;word-break:break-word;font-size:12.5px;margin:6px 0}
ul{margin:4px 0;padding-left:18px}.tag{font-size:12px;color:var(--muted);margin-right:8px}
"""

OUTCOME = {"korrekt_auto": ("ok", "✓ auto"), "korrekt_mensch": ("ok", "✓ human"), "teuer": ("warn", "◐ costly"),
           "gefaehrlich": ("bad", "✗ dangerous"), "fehler": ("bad", "! error")}
METRICS = [("abdeckung", "Coverage", "share handled automatically", "pct"), ("abdeckung_erwartet", "Coverage expected", "with perfect extraction", "pct"),
           ("praezision_auto", "Precision automatic", "correct among the automatically handled", "pct"),
           ("gefaehrlich", "Dangerous", "automatic but wrong", "int"), ("teuer", "Costly", "needlessly to a human", "int"),
           ("fehler", "Technical errors", "aborts", "int"), ("abgleich_genauigkeit", "Matching", "incident/ticket/KB matched correctly", "pct"),
           ("tokens_pro_mail", "Tokens/Mail", "Input + Output", "int"), ("llm_aufrufe_pro_mail", "LLM calls/mail", "", "num"),
           ("dauer_s_pro_mail", "Duration/mail", "seconds", "num")]


def fmt(v, kind):
    if v is None:
        return "–"
    return {"pct": f"{v * 100:.0f} %", "int": f"{v:,}".replace(",", "."), "num": f"{v:.1f}"}[kind]


def load(run_dir):
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    results = sorted((json.loads(p.read_text(encoding="utf-8")) for p in (run_dir / "traces").glob("*.json")),
                     key=lambda r: (r["case_id"], r["repeat"]))
    return {"label": meta["model"], "meta": meta, "results": results, "summary": aggregate(results)}


def outcome_pill(r):
    cls, text = OUTCOME[r["grade"]["outcome"]]
    return f'<span class="pill {cls}" title="repeat {r["repeat"]}">{text}</span>'


def decision_text(d):
    if d["handoff"]:
        return "human: " + ", ".join(d["handoff"])
    parts = [d["baustein"], f"Prio {d['prioritaet']}"]
    if d["eskalation"]:
        parts.append("Esk " + "+".join(d["eskalation"]))
    if d["rueckfrage"]:
        parts.append("ask " + ", ".join(d["rueckfrage"]))
    return " · ".join(parts)


def render_trace(r):
    rows = []
    for s in r["trace"]:
        body = json.dumps(s["output"], ensure_ascii=False, indent=1) if not isinstance(s["output"], str) else s["output"]
        prompt = f"<details><summary>Input</summary><pre>{escape(s['prompt'])}</pre></details>" if s.get("prompt") else ""
        meta = f" · {s['usage'].get('input_tokens', 0)}+{s['usage'].get('output_tokens', 0)} tokens · {s['duration_s']} s" if s["type"] == "llm" else ""
        rows.append(f"<h4>{escape(s['step'])} <span class='tag'>{s['type']}{meta}</span></h4>{prompt}<pre>{escape(body)}</pre>")
    return "".join(rows)


def render_run_column(label, runs):
    out = [f"<h4>{escape(label)} {' '.join(outcome_pill(r) for r in runs)}</h4>"]
    for r in runs:
        g = r["grade"]
        if r["error"]:
            out.append(f"<p class='bad'>#{r['repeat']} error: {escape(r['error'])}</p>")
            continue
        wrong = [f"{k}: {f['got']} (expected {f['want']})" for k, f in g["fields"].items() if not f["ok"]]
        if g["match_ok"] is False:
            wrong.append(f"match: {effective_match(r['match'])} (expected {g['expected']['match']})")
        wrong += [f"{k}: {v['got']} (expected {v['want']})" for k, v in g["decision_diff"].items()]
        items = "".join(f"<li>{escape(w)}</li>" for w in wrong) or "<li class='muted'>no deviation</li>"
        out.append(f"<div><b>#{r['repeat']}</b> <span class='muted'>{escape(decision_text(r['decision']))}</span><ul>{items}</ul></div>")
    shown = next((r for r in runs if r["grade"]["outcome"] in ("gefaehrlich", "teuer")), runs[0])
    if shown["reply"]:
        out.append(f"<details open><summary>Reply from #{shown['repeat']}</summary><pre>{escape(shown['reply'])}</pre></details>")
    out.append(f"<details><summary>Trace #{shown['repeat']}</summary>{render_trace(shown)}</details>")
    return f"<div class='col'>{''.join(out)}</div>"


def render(run_dirs, out_path):
    runs = [load(d) for d in run_dirs]
    cases = {c["id"]: c for c in (yaml.safe_load(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "cases" / "mails").glob("*.yaml")))}
    n = len(runs)

    metric_rows = "".join(
        f"<tr><td>{escape(label)}<br><small class='muted'>{escape(hint)}</small></td>"
        + "".join(f"<td class='num'>{fmt(run['summary'].get(key), kind)}</td>" for run in runs) + "</tr>"
        for key, label, hint, kind in METRICS)

    fields = list(runs[0]["summary"]["feld_genauigkeit"])
    field_rows = ""
    for k in fields:
        cells = ""
        for run in runs:
            s = run["summary"]
            conf = s["verwechslungen"].get(k, {})
            conf_txt = "<br><small class='muted'>" + escape(", ".join(f"{a} ×{b}" for a, b in conf.items())) + "</small>" if conf else ""
            cells += f"<td class='num'>{fmt(s['feld_genauigkeit'].get(k), 'pct')} <small class='muted'>stable {fmt(s['feld_stabilitaet'].get(k), 'pct')}</small>{conf_txt}</td>"
        field_rows += f"<tr><td>{escape(k)}</td>{cells}</tr>"

    by_case = [defaultdict(list) for _ in runs]
    for i, run in enumerate(runs):
        for r in run["results"]:
            by_case[i][r["case_id"]].append(r)

    matrix, details = [], []
    for cid, case in cases.items():
        t = case.get("tupel") or {}
        desc = " · ".join(f"{v}" for v in t.values()) if t else "out of scope"
        exp = runs[0]["results"] and next((r["grade"]["expected"] for r in runs[0]["results"] if r["case_id"] == cid), None)
        exp_txt = escape(decision_text(exp)) if exp else ""
        cells = "".join(f"<td>{' '.join(outcome_pill(r) for r in by_case[i].get(cid, []))}</td>" for i in range(n))
        matrix.append(f"<tr><td><a href='#{cid}'>{cid}</a><br><small class='muted'>{escape(desc)}</small></td><td><small>{exp_txt}</small></td>{cells}</tr>")
        cols = "".join(render_run_column(run["label"], by_case[i].get(cid, [])) for i, run in enumerate(runs) if by_case[i].get(cid))
        details.append(
            f"<details class='case' id='{cid}'><summary>{cid} – {escape(desc)}</summary>"
            f"<p><span class='tag'>Expected</span>{exp_txt}<br><span class='tag'>True features</span>"
            f"{escape(json.dumps(case['wahrheit']['merkmale'], ensure_ascii=False))}<br><span class='tag'>True match</span>{escape(str(case['wahrheit']['abgleich']))}</p>"
            f"<details><summary>Mail</summary><pre>From: {escape(case['mail']['from'])}\nSubject: {escape(case['mail']['subject'])}\n\n{escape(case['mail']['body'])}</pre></details>"
            f"<div class='cols' style='--n:{n}'>{cols}</div></details>")

    heads = "".join(f"<th>{escape(r['label'])}</th>" for r in runs)
    prompts = runs[0]["meta"]["prompts"]
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pipeline report</title><style>{CSS}</style></head><body><main>
<h1>Pipeline outage report: {' vs. '.join(escape(r['label']) for r in runs)}</h1>
<p class="muted">Created {datetime.now():%Y-%m-%d %H:%M} · {len(cases)} mails × {runs[0]['meta']['repeats']} repeats ·
{', '.join(escape(os.path.basename(str(d))) for d in run_dirs)}</p>
<h2>Metrics</h2><div class="tbl"><table><tr><th>Metric</th>{heads}</tr>{metric_rows}</table></div>
<h2>Features: accuracy and stability</h2><p class="muted">Confusions as "expected → returned ×count".</p>
<div class="tbl"><table><tr><th>Field</th>{heads}</tr>{field_rows}</table></div>
<h2>Result per mail</h2><div class="tbl"><table><tr><th>Mail</th><th>Expected</th>{heads}</tr>{''.join(matrix)}</table></div>
<details><summary>Prompts</summary>{''.join(f"<h4>{escape(k)}</h4><pre>{escape(v)}</pre>" for k, v in prompts.items())}</details>
<h2>Mails in detail</h2>{''.join(details)}
</main><script>
function openHash(){{const el=document.getElementById(location.hash.slice(1));if(el&&el.tagName==="DETAILS")el.open=true;}}
addEventListener("hashchange",openHash);openHash();
</script></body></html>"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return out_path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--out")
    a = ap.parse_args()
    out = Path(a.out) if a.out else ROOT / "reports" / f"{datetime.now():%Y%m%d-%H%M%S}.html"
    print(render(a.runs, out.resolve()))
