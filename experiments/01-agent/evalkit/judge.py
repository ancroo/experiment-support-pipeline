"""LLM-as-judge: grades the checklist of a case (yes/no per criterion).

Judge prompt and criteria are German, like the replies they grade.

For an existing run:  uv run python -m evalkit.judge runs/<run> [--judge-model claude-opus]
"""

import argparse
import asyncio
import json
from pathlib import Path

import yaml

from .backends import claude_sdk
from .cases import load_cases
from .grade import aggregate, print_report
from .tools import DATA, ROOT, to_json

LANGUAGES = {"de": "Deutsch", "en": "Englisch"}

SYSTEM = """Du bist ein strenger, fairer Prüfer für E-Mail-Antworten eines Software-Supports.
Du bekommst die Kundenmail, alle Informationen, die dem Support vorlagen, das Support-Handbuch,
die gesendete Antwort und interne Eskalationen. Bewerte jedes Kriterium einzeln.

- Bewerte nur, was tatsächlich in der Antwort bzw. Eskalation steht, nicht was gemeint sein könnte.
- Ein Kriterium ist erfüllt, wenn sein Kern klar erfüllt ist. Abweichende Formulierungen sind in Ordnung.
- Kriterien der Form "Nennt kein X / Sagt nicht X" sind erfüllt, wenn X nicht vorkommt.
- Im Zweifel: nicht erfüllt.
- Begründe jedes Urteil in einem Satz, bevor du es fällst."""

SCHEMA = {
    "type": "object",
    "properties": {
        "criteria": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "nr": {"type": "integer"},
                    "reason": {"type": "string"},
                    "passed": {"type": "boolean"},
                },
                "required": ["nr", "reason", "passed"],
            },
        }
    },
    "required": ["criteria"],
}


def criteria_for(case):
    """Case-specific checklist + general criteria. kind: case | sprache (language) | faktentreue (grounding)."""
    items = [{"kind": "case", "criterion": c} for c in case["expected"]["checklist"]]
    reply = case["expected"]["reply"]
    if reply["required"]:
        items.append({"kind": "sprache", "criterion": f"Die Antwort ist auf {LANGUAGES[reply['language']]} verfasst."})
        items.append({
            "kind": "faktentreue",
            "criterion": "Die Antwort enthält keine Fakten (Beträge, Termine, Fristen, Menüpfade, Ticketnummern, Zusagen), "
            "die weder aus der Kundenmail noch aus den Tool-Ergebnissen noch aus dem Handbuch stammen. "
            "Auch vage Ortsangaben in der Software ('in der Regel im Info-Bereich', 'unter Hilfe') zählen als erfunden, "
            "wenn sie nicht in einem Artikel der Wissensdatenbank stehen.",
        })
    return items


def build_prompt(trace, items):
    actions = trace["actions"]
    info = [a for a in actions if a["tool"] in ("lookup_customer", "get_ticket_history", "get_invoices", "get_system_status", "search_kb") and a["ok"]]
    replies = [a["args"] for a in actions if a["tool"] == "send_reply" and a["ok"]]
    escalations = [{**a["args"], "ticket": a["result"].get("ticket")} for a in actions if a["tool"] == "escalate" and a["ok"]]
    credits = [a["args"] for a in actions if a["tool"] == "grant_credit" and a["ok"]]

    parts = ["## Kundenmail", trace["user_message"], "", "## Informationen, die dem Support vorlagen (Tool-Ergebnisse)"]
    for a in info:
        parts += [f"### {a['tool']}({json.dumps(a['args'], ensure_ascii=False)})", to_json(a["result"])]
    if not info:
        parts.append("(keine)")
    parts += ["", "## Support-Handbuch", (DATA / "richtlinien.md").read_text(encoding="utf-8"), "", "## Gesendete Antwort"]
    for r in replies:
        parts += [f"An: {', '.join(r['to'])}", f"CC: {', '.join(r['cc']) or '-'}", f"Betreff: {r['subject']}", "", r["body"], ""]
    parts.append("## Interne Eskalationen")
    parts += [f"- an {e['team']} (Priorität {e['priority']}, vom System vergebene Nummer {e['ticket']}): {e['summary']}" for e in escalations] or ["(keine)"]
    parts.append("## Gebuchte Gutschriften")
    parts += [f"- {c['amount_eur']} € für {c['customer_id']}: {c['reason']}" for c in credits] or ["(keine)"]
    parts += ["", "## Zu prüfende Kriterien"]
    parts += [f"{i}. {it['criterion']}" for i, it in enumerate(items, 1)]
    return "\n".join(parts)


async def judge_trace(case, trace, cfg, model_key):
    items = criteria_for(case)
    if not items:
        return {"skipped": True, "passed": True, "criteria": []}
    replied = any(a["tool"] == "send_reply" and a["ok"] for a in trace["actions"])
    if case["expected"]["reply"]["required"] and not replied:
        crit = [{**it, "passed": False, "reason": "Keine Antwort gesendet."} for it in items]
        return {"skipped": False, "passed": False, "criteria": crit, "model": None}

    data, cost = await claude_sdk.complete_json(cfg, SYSTEM, build_prompt(trace, items), SCHEMA)
    verdicts = {v["nr"]: v for v in data["criteria"]}
    crit = []
    for i, it in enumerate(items, 1):
        v = verdicts.get(i, {"passed": False, "reason": "Vom Judge nicht bewertet."})
        crit.append({**it, "passed": v["passed"], "reason": v["reason"]})
    return {"skipped": False, "passed": all(c["passed"] for c in crit), "criteria": crit, "model": model_key, "cost_usd": cost}


def needs_judging(trace):
    j = trace.get("judge")
    return j is None or bool(j.get("error"))


async def judge_run(run_dir, model_key="claude-opus", concurrency=4, only_errors=False, case_ids=None):
    run_dir = Path(run_dir)
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    cfg = config["models"][model_key]
    cases = {c["id"]: c for c in load_cases("all")}
    sem = asyncio.Semaphore(concurrency)

    async def one(path):
        async with sem:
            trace = json.loads(path.read_text(encoding="utf-8"))
            if only_errors and not needs_judging(trace):
                return trace
            if case_ids and not any(trace["case_id"].startswith(c) for c in case_ids):
                return trace
            try:
                trace["judge"] = await judge_trace(cases[trace["case_id"]], trace, cfg, model_key)
            except Exception as e:
                trace["judge"] = {"skipped": False, "passed": False, "criteria": [], "error": f"{type(e).__name__}: {e}"}
            path.write_text(json.dumps(trace, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"⚖ {trace['case_id']} #{trace['repeat']}: {'✓' if trace['judge']['passed'] else '✗'}", flush=True)
            return trace

    results = await asyncio.gather(*(one(p) for p in sorted((run_dir / "traces").glob("*.json"))))
    summary = aggregate(results)
    (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return results, summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--judge-model", default="claude-opus")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--only-errors", action="store_true", help="only grade traces without a verdict or with a judge error")
    ap.add_argument("--cases", help="re-grade only these cases, e.g. c15,c18")
    a = ap.parse_args()
    cases = a.cases.split(",") if a.cases else None
    results, summary = asyncio.run(judge_run(a.run_dir, a.judge_model, a.concurrency, a.only_errors, cases))
    print_report(results, summary)
