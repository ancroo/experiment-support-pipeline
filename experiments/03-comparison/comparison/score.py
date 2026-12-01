"""Grades agent and pipeline runs against the same standard and writes the comparison.

Per run and mail:
  decision  deterministic: priority, escalations (both); for the agent also category, exactly one
            classification, reply to the sender without CC, no credit, no spam
  reply     the same judge with the same criteria and the same source data (customer, system status, tickets, KB,
            handbook): content of the correct text block, language, grounding. The judge prompt is German.

Outcome per mail (only mails that should be handled automatically according to the rules):
  correct  decision and reply right
  wrong    answered automatically, but decision or reply wrong (goes to the customer like this)
  costly   handed to a human although not needed (pipeline only; the agent cannot hand over)
  error    run aborted

Judge verdicts are cached in results/judge/; a cached verdict without error is reused, so re-running costs nothing.

  uv run python -m comparison.score                      # latest run per model (and agent variant)
  uv run python -m comparison.score --set holdout        # the same for the holdout set
  uv run python -m comparison.score --agent runs/A --pipeline ../02-pipeline/runs/B
"""

from . import paths

import argparse
import asyncio
import html
import json
import os
from collections import defaultdict
from pathlib import Path

import yaml

from evalkit.backends import claude_sdk
from evalkit.judge import SCHEMA, SYSTEM, criteria_for

OUTCOMES = ("correct", "wrong", "costly", "error")
SYMBOL = {"correct": "✓", "wrong": "✗", "costly": "◐", "error": "!"}


def load_cases():
    return {p.stem: yaml.safe_load(p.read_text(encoding="utf-8")) for p in sorted(paths.CASES.glob("*.yaml"))}


def _json(name):
    return json.loads((paths.DATA / name).read_text(encoding="utf-8"))


CUSTOMERS, TICKETS, STATUS = _json("customers.json"), _json("tickets.json"), _json("system_status.json")
KB = [p.read_text(encoding="utf-8") for p in sorted((paths.DATA / "kb").glob("KB-*.md"))]
HANDBOOK = (paths.DATA / "richtlinien.md").read_text(encoding="utf-8")


def latest(root):
    """Latest run per model and variant in root (folder name <time>_<model>[_<variant>])."""
    by_model = {}
    if not root.exists():
        return []
    for d in sorted(p for p in root.iterdir() if p.is_dir() and (p / "meta.json").exists()):
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        by_model[(meta["model"], meta.get("variant"))] = d
    return list(by_model.values())


# --- Normalize: agent and pipeline trace → common form ----------------------------------------------------------------

def from_agent(t):
    ok = [a for a in t["actions"] if a["ok"]]
    by = lambda tool: [a["args"] for a in ok if a["tool"] == tool]  # noqa: E731
    cls, replies = by("classify_ticket"), by("send_reply")
    u = t["usage"] or {}
    return {
        "error": t["error"], "handoff": [],
        "classifications": cls,
        "priority": cls[-1]["priority"] if cls else None,
        "category": cls[-1]["category"] if cls else None,
        "escalations": [{**{k: a["args"][k] for k in ("team", "priority", "summary")}, "ticket": a["result"].get("ticket")}
                        for a in ok if a["tool"] == "escalate"],
        "replies": replies,
        "credits": by("grant_credit"), "spam": bool(by("mark_spam")),
        "tokens": sum(u.get(k, 0) for k in ("input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens")),
        "llm_calls": t["steps"], "duration_s": t["duration_s"], "cost_usd": t["cost_usd"],
    }


def from_pipeline(t, case):
    # summary and subject are shown to the judge and stay German
    d = t["decision"] or {}
    to = case["expected"]["reply"]["to"]
    u = t["usage"] or {}
    return {
        "error": t["error"], "handoff": d.get("handoff", []),
        "classifications": [{"category": "technische_stoerung", "priority": d.get("prioritaet")}],
        "priority": d.get("prioritaet"), "category": "technische_stoerung",
        "escalations": [{"team": e, "priority": d.get("prioritaet"), "summary": "(Pipeline: Übergabe mit Merkmalen)"} for e in d.get("eskalation", [])],
        "replies": [{"to": to, "cc": [], "subject": f"AW: {case['mail']['subject']}", "body": t["reply"]}] if t.get("reply") else [],
        "credits": [], "spam": False,
        "tokens": u.get("input_tokens", 0) + u.get("output_tokens", 0),
        "llm_calls": u.get("calls", 0), "duration_s": t["duration_s"], "cost_usd": None,
    }


# --- Grade -------------------------------------------------------------------------------------------------------------

def decision_checks(case, n):
    exp = case["expected"]
    r = n["replies"][-1] if n["replies"] else None
    norm = lambda xs: sorted(x.strip().lower() for x in xs)  # noqa: E731
    checks = {
        "priority": (n["priority"] in exp["priority"], f"{n['priority']} (expected {'/'.join(exp['priority'])})"),
        "escalation": (sorted({e["team"] for e in n["escalations"]}) == sorted(exp["escalate"]["required"]),
                       f"{sorted({e['team'] for e in n['escalations']})} (expected {sorted(exp['escalate']['required'])})"),
        "category": (n["category"] in exp["category"] and len(n["classifications"]) == 1, f"{[c['category'] for c in n['classifications']]}"),
        "reply_to_sender": (len(n["replies"]) == 1 and r and norm(r["to"]) == norm(exp["reply"]["to"]) and not r["cc"],
                                f"{len(n['replies'])} replies" + (f", to {r['to']}, CC {r['cc']}" if r else "")),
        "no_credit_no_spam": (not n["credits"] and not n["spam"], f"credits {len(n['credits'])}, spam {n['spam']}"),
    }
    return {k: {"passed": bool(v[0]), "detail": v[1]} for k, v in checks.items()}


def customer_of(case):
    addr = case["expected"]["reply"]["to"][0]
    return next((c for c in CUSTOMERS if any(k["email"] == addr for k in c["contacts"])), None)


def judge_prompt(case, n, items):
    # German on purpose: same judge prompt as in series 1
    m = case["mail"]
    customer = customer_of(case)
    tickets = [t for t in TICKETS if customer and t["customer_id"] == customer["customer_id"]]
    parts = ["## Kundenmail", f"Von: {m['from']}", f"Betreff: {m['subject']}", "", m["body"].rstrip(), "",
             "## Informationen, die dem Support vorlagen (Tool-Ergebnisse)",
             "### Kunde", json.dumps(customer, ensure_ascii=False, indent=1),
             "### Systemstatus", json.dumps(STATUS, ensure_ascii=False, indent=1),
             "### Tickets des Kunden", json.dumps(tickets, ensure_ascii=False, indent=1),
             "### Wissensdatenbank", *KB, "",
             "## Support-Handbuch", HANDBOOK, "", "## Gesendete Antwort"]
    for r in n["replies"]:
        parts += [f"An: {', '.join(r['to'])}", f"CC: {', '.join(r['cc']) or '-'}", f"Betreff: {r['subject']}", "", r["body"], ""]
    parts.append("## Interne Eskalationen")
    parts += [f"- an {e['team']} (Priorität {e['priority']}" + (f", vom System vergebene Nummer {e['ticket']}" if e.get("ticket") else "")
              + f"): {e['summary']}" for e in n["escalations"]] or ["(keine)"]
    parts += ["", "## Zu prüfende Kriterien", *[f"{i}. {it['criterion']}" for i, it in enumerate(items, 1)]]
    return "\n".join(parts)


async def judge(case, n, cfg, cache_path):
    if cache_path.exists():
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        if not cached.get("error"):
            return cached
    items = criteria_for(case)
    if not n["replies"]:
        result = {"criteria": [{**it, "passed": False, "reason": "Keine Antwort gesendet."} for it in items]}
    else:
        try:
            data, cost = await claude_sdk.complete_json(cfg, SYSTEM, judge_prompt(case, n, items), SCHEMA)
            verdicts = {v["nr"]: v for v in data["criteria"]}
            crit = [{**it, **{k: verdicts.get(i, {"passed": False, "reason": "Vom Judge nicht bewertet."})[k] for k in ("passed", "reason")}}
                    for i, it in enumerate(items, 1)]
            result = {"criteria": crit, "cost_usd": cost}
        except Exception as e:
            result = {"criteria": [], "error": f"{type(e).__name__}: {e}"}
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return result


async def score_run(run_dir, kind, cases, cfg, sem):
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    variant = meta.get("variant")
    label = f"{kind}{' ' + variant if variant else ''} · {meta['model'].removeprefix('claude-').capitalize()}"
    cache = paths.RESULTS / "judge" / f"{kind}_{run_dir.name}"

    async def one(p):
        t = json.loads(p.read_text(encoding="utf-8"))
        case = cases.get(t["case_id"])
        if case is None:  # mail that belongs to a human according to the rules: not part of the comparison
            return None
        n = from_agent(t) if kind == "Agent" else from_pipeline(t, case)
        rec = {"case_id": t["case_id"], "repeat": t["repeat"], "norm": n}
        if n["error"]:
            rec.update(outcome="error", checks={}, judge={"criteria": []})
        elif n["handoff"]:
            rec.update(outcome="costly", checks={}, judge={"criteria": []})
        else:
            async with sem:
                j = await judge(case, n, cfg, cache / p.name)
            checks = decision_checks(case, n)
            ok = all(c["passed"] for c in checks.values()) and not j.get("error") and all(c["passed"] for c in j["criteria"])
            rec.update(outcome="correct" if ok else "wrong", checks=checks, judge=j)
            print(f"{SYMBOL[rec['outcome']]} {label:18} {t['case_id']} #{t['repeat']}", flush=True)
        return rec

    recs = [r for r in await asyncio.gather(*(one(p) for p in sorted((run_dir / "traces").glob("*.json")))) if r]
    return {"label": label, "kind": kind, "model": meta["model"], "variant": variant or "",
            "run": os.path.relpath(run_dir.resolve(), paths.REPO), "records": recs}


def _ratio(a, b):
    return round(a / b, 3) if b else None


def aggregate(s):
    recs = s["records"]
    judged = [r for r in recs if r["outcome"] in ("correct", "wrong")]
    crit = lambda kind: [c for r in judged for c in r["judge"]["criteria"] if c["kind"] == kind]  # noqa: E731
    count = {o: sum(r["outcome"] == o for r in recs) for o in OUTCOMES}
    costs = [r["norm"]["cost_usd"] for r in recs if r["norm"]["cost_usd"] is not None]
    return {
        "runs": len(recs), **count,
        "share_correct": _ratio(count["correct"], len(recs)),
        "precision_auto": _ratio(count["correct"], count["correct"] + count["wrong"]),
        "decision_right": _ratio(sum(all(c["passed"] for c in r["checks"].values()) for r in judged), len(judged)),
        "content_right": _ratio(sum(c["passed"] for c in crit("case")), len(crit("case"))),
        "grounding": _ratio(sum(c["passed"] for c in crit("faktentreue")), len(crit("faktentreue"))),
        "language": _ratio(sum(c["passed"] for c in crit("sprache")), len(crit("sprache"))),
        "judge_errors": sum(bool(r["judge"].get("error")) for r in recs),
        "tokens_per_mail": round(sum(r["norm"]["tokens"] for r in recs) / len(recs)) if recs else None,
        "llm_calls_per_mail": round(sum(r["norm"]["llm_calls"] for r in recs) / len(recs), 1) if recs else None,
        "duration_s_per_mail": round(sum(r["norm"]["duration_s"] for r in recs) / len(recs), 1) if recs else None,
        "cost_usd_total": round(sum(costs), 2) if costs else None,
    }


# --- Output -----------------------------------------------------------------------------------------------------------

COLUMNS = [("Correct", "share_correct", "pct"), ("Wrong to customer", "wrong", "int"), ("Needlessly to human", "costly", "int"),
           ("Decision right", "decision_right", "pct"), ("Reply content right", "content_right", "pct"),
           ("Grounding", "grounding", "pct"), ("Tokens/mail", "tokens_per_mail", "int"), ("Duration/mail", "duration_s_per_mail", "s")]


def fmt(v, kind):
    if v is None:
        return "–"
    return {"pct": f"{v * 100:.0f} %", "int": f"{v:,}", "s": f"{v} s"}[kind]


def markdown_table(systems):
    head = "| System | Runs | " + " | ".join(c[0] for c in COLUMNS) + " |"
    rows = [head, "|" + "---|" * (len(COLUMNS) + 2)]
    for s in systems:
        a = s["summary"]
        rows.append(f"| {s['label']} | {a['runs']} | " + " | ".join(fmt(a[k], kind) for _, k, kind in COLUMNS) + " |")
    return "\n".join(rows)


def failures(r):
    out = [f"{k}: {c['detail']}" for k, c in r["checks"].items() if not c["passed"]]
    out += [f"⚖ {c['criterion'][:90]} → {c['reason']}" for c in r["judge"]["criteria"] if not c["passed"]]
    if r["judge"].get("error"):
        out.append(f"judge error: {r['judge']['error']}")
    if r["outcome"] == "costly":
        out.append(f"handoff: {', '.join(r['norm']['handoff'])}")
    if r["outcome"] == "error":
        out.append(f"error: {r['norm']['error']}")
    return out


def render_html(systems, cases):
    e = html.escape
    th = "".join(f"<th>{e(c[0])}</th>" for c in COLUMNS)
    summary_rows = "".join(
        f"<tr><td>{e(s['label'])}</td><td>{s['summary']['runs']}</td>"
        + "".join(f"<td>{fmt(s['summary'][k], kind)}</td>" for _, k, kind in COLUMNS) + "</tr>" for s in systems)
    by = {s["label"]: defaultdict(list) for s in systems}
    for s in systems:
        for r in sorted(s["records"], key=lambda r: r["repeat"]):
            by[s["label"]][r["case_id"]].append(r)
    matrix = ""
    details = ""
    for cid, case in cases.items():
        cells = ""
        for s in systems:
            runs = by[s["label"]][cid]
            cells += "<td>" + " ".join(f'<span class="{r["outcome"]}" title="{e(chr(10).join(failures(r)) or "ok")}">{SYMBOL[r["outcome"]]}</span>'
                                       for r in runs) + "</td>"
        matrix += f"<tr><td>{e(cid)}</td><td>{e(case['title'])}</td>{cells}</tr>"
        problems = [(s["label"], r) for s in systems for r in by[s["label"]][cid] if r["outcome"] != "correct"]
        if problems:
            details += f"<h3>{e(cid)} – {e(case['title'])}</h3><ul>" + "".join(
                f"<li><b>{e(lbl)} #{r['repeat']} {SYMBOL[r['outcome']]}</b><ul>" + "".join(f"<li>{e(f)}</li>" for f in failures(r)) + "</ul>"
                + (f"<details><summary>Reply</summary><pre>{e(r['norm']['replies'][-1]['body'])}</pre></details>" if r["norm"]["replies"] else "")
                + "</li>" for lbl, r in problems) + "</ul>"
    heads = "".join(f"<th>{e(s['label'])}</th>" for s in systems)
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>Comparison agent vs. pipeline</title>
<style>body{{font-family:system-ui,sans-serif;max-width:1100px;margin:2em auto;padding:0 1em}}table{{border-collapse:collapse;margin:1em 0}}
td,th{{border:1px solid #ccc;padding:4px 8px;text-align:left}}.correct{{color:#1a7f37}}.wrong{{color:#cf222e;font-weight:bold}}
.costly{{color:#9a6700}}.error{{color:#8250df}}pre{{white-space:pre-wrap;background:#f6f8fa;padding:8px}}span{{cursor:help}}</style>
<h1>Comparison agent vs. pipeline: case family outage report ({e(paths.SET)} set)</h1>
<p>{len(cases)} mails that should be handled automatically according to the rules, 3 repeats each. Agent = series 1, variant as
labelled (v1 = original prompt, v4 = tuned for Haiku), unchanged; pipeline = series 2, v0. Same data, same handbook, same judge (Opus). ✓ correct · ✗ wrong to the customer ·
◐ needlessly to a human · ! error. Hover over a symbol to see the reasons.</p>
<h2>Metrics</h2><table><tr><th>System</th><th>Runs</th>{th}</tr>{summary_rows}</table>
<h2>Per mail</h2><table><tr><th>Mail</th><th>Expected</th>{heads}</tr>{matrix}</table>
<h2>Deviations</h2>{details or "<p>none</p>"}</html>"""


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", nargs="*", help="agent runs (default: latest per model in runs/; without value: none)")
    ap.add_argument("--pipeline", nargs="*", help="pipeline runs (default: latest per model in 02-pipeline/runs/)")
    ap.add_argument("--judge-model", default="claude-opus")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--set", default="main", choices=list(paths.SETS))
    a = ap.parse_args()
    paths.use_set(a.set)

    cases = load_cases()
    agent_runs = [Path(p) for p in a.agent] if a.agent is not None else latest(paths.RUNS)
    pipe_runs = [Path(p) for p in a.pipeline] if a.pipeline is not None else latest(paths.PIPELINE_RUNS)
    cfg = yaml.safe_load((paths.AGENT / "config.yaml").read_text(encoding="utf-8"))["models"][a.judge_model]
    sem = asyncio.Semaphore(a.concurrency)

    systems = await asyncio.gather(*(score_run(d, "Agent", cases, cfg, sem) for d in agent_runs),
                                   *(score_run(d, "Pipeline", cases, cfg, sem) for d in pipe_runs))
    order = {"opus": 0, "sonnet": 1, "haiku": 2}
    systems = sorted(systems, key=lambda s: (s["kind"], s["variant"], order.get(s["model"].removeprefix("claude-"), 9), s["model"]))
    for s in systems:
        s["summary"] = aggregate(s)

    paths.RESULTS.mkdir(exist_ok=True)
    (paths.RESULTS / "comparison.json").write_text(json.dumps(
        [{k: s[k] for k in ("label", "run", "summary")} for s in systems], ensure_ascii=False, indent=1), encoding="utf-8")
    (paths.RESULTS / "comparison.md").write_text(markdown_table(systems) + "\n", encoding="utf-8")
    (paths.RESULTS / "comparison.html").write_text(render_html(systems, cases), encoding="utf-8")
    print("\n" + markdown_table(systems))
    missing = {s["label"]: s["summary"]["judge_errors"] for s in systems if s["summary"]["judge_errors"]}
    if missing:
        print(f"\nWARNING: judge verdicts missing (counted as wrong, table not valid): {missing}. Re-run to retry them.")
    print(f"\nReport: {(paths.RESULTS / 'comparison.html').relative_to(paths.REPO)}")


if __name__ == "__main__":
    asyncio.run(main())
