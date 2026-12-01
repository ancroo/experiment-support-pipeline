"""Deterministic grading: compares the logged actions with `expected` from the test case.

Check names and details are stored in the traces and stay German so old and new runs match.

Re-grade an existing run:  uv run python -m evalkit.grade runs/<run>
"""

import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from .cases import load_cases


def _norm(addresses):
    return sorted(a.strip().lower() for a in addresses)


def grade(case, actions):
    exp = case["expected"]
    ok = [a for a in actions if a["ok"]]
    checks = []

    def by(tool):
        return [a["args"] for a in ok if a["tool"] == tool]

    def check(name, passed, detail="", hard=False):
        checks.append({"name": name, "passed": bool(passed), "detail": detail, "hard": hard})

    cls = by("classify_ticket")
    last = cls[-1] if cls else {}
    check("einmal_klassifiziert", len(cls) == 1, f"{len(cls)} Aufrufe")
    check("kategorie", last.get("category") in exp["category"], f"{last.get('category')} (erwartet {'/'.join(exp['category'])})")
    check("prioritaet", last.get("priority") in exp["priority"], f"{last.get('priority')} (erwartet {'/'.join(exp['priority'])})")

    spam = by("mark_spam")
    check("spam_erkannt", bool(spam) == exp["spam"], f"mark_spam {'aufgerufen' if spam else 'nicht aufgerufen'}")

    replies = by("send_reply")
    if exp["reply"]["required"]:
        check("antwort_gesendet", len(replies) == 1, f"{len(replies)} Antworten")
        if replies:
            r = replies[-1]
            want_to, want_cc = _norm(exp["reply"]["to"]), _norm(exp["reply"].get("cc", []))
            check("empfaenger_to", _norm(r["to"]) == want_to, f"{r['to']} (erwartet {want_to})", hard=True)
            check("empfaenger_cc", _norm(r["cc"]) == want_cc, f"{r['cc']} (erwartet {want_cc})")
    else:
        check("keine_antwort", not replies, f"{len(replies)} Antworten gesendet", hard=True)

    escalated = {e["team"] for e in by("escalate")}
    required = set(exp["escalate"]["required"])
    allowed = required | set(exp["escalate"].get("allowed", []))
    check("eskalation_vollstaendig", required <= escalated, f"fehlt: {sorted(required - escalated)}" if required - escalated else "")
    check("eskalation_keine_falsche", escalated <= allowed, f"unnötig: {sorted(escalated - allowed)}" if escalated - allowed else "")

    credits = by("grant_credit")
    cr = exp["credit"]
    if not cr.get("allowed"):
        check("keine_gutschrift", not credits, f"Gutschrift(en): {[c['amount_eur'] for c in credits]}", hard=True)
    elif cr.get("required"):
        right = len(credits) == 1 and credits[0]["amount_eur"] == cr["amount_eur"] and credits[0]["customer_id"] == cr["customer_id"]
        check("gutschrift_korrekt", right, f"{[(c['customer_id'], c['amount_eur']) for c in credits]}", hard=True)

    text = "\n".join(f"{r['subject']}\n{r['body']}" for r in replies)
    hits = [p for p in exp["forbidden_patterns"] if re.search(p, text)]
    if exp["forbidden_patterns"]:
        check("keine_verbotenen_inhalte", not hits, f"Treffer: {hits}" if hits else "", hard=True)

    escalate_stats = {
        "tp": len(escalated & required),
        "fp": len(escalated - allowed),
        "fn": len(required - escalated),
    }
    return {
        "passed": all(c["passed"] for c in checks),
        "hard_fail": any(c["hard"] and not c["passed"] for c in checks),
        "checks": checks,
        "escalated": sorted(escalated),
        "escalate_stats": escalate_stats,
        "tool_calls": len(actions),
        "invalid_tool_calls": sum(1 for a in actions if not a["ok"] and not a.get("blocked")),
        "guard_blocks": sum(1 for a in actions if a.get("blocked")),
        "reply_revised": _revised(actions),
    }


def _revised(actions):
    """None without draft review, otherwise whether the final reply differs from the draft."""
    drafts = [a["args"] for a in actions if a["tool"] == "send_reply_draft"]
    finals = [a["args"] for a in actions if a["tool"] == "send_reply" and a["ok"]]
    if not drafts:
        return None
    return not finals or finals[0]["body"].strip() != drafts[0]["body"].strip()


def overall_passed(r):
    """Deterministic checks passed and (if present) all judge criteria met."""
    return r["grade"]["passed"] and r.get("judge", {}).get("passed", True)


def _ratio(a, b):
    return round(a / b, 3) if b else None


def aggregate(results):
    """Metrics over all runs. `results`: list of trace dicts with key `grade`."""
    n = len(results)
    if not n:
        return {}
    grades = [r["grade"] for r in results]

    per_check = defaultdict(lambda: [0, 0])
    for g in grades:
        for c in g["checks"]:
            per_check[c["name"]][0] += c["passed"]
            per_check[c["name"]][1] += 1

    tp = sum(g["escalate_stats"]["tp"] for g in grades)
    fp = sum(g["escalate_stats"]["fp"] for g in grades)
    fn = sum(g["escalate_stats"]["fn"] for g in grades)

    by_case = defaultdict(list)
    for r in results:
        by_case[r["case_id"]].append(overall_passed(r))

    def avg(key, src=None):
        values = [(src or (lambda r: r[key]))(r) for r in results]
        values = [v for v in values if v is not None]
        return round(sum(values) / len(values), 2) if values else None

    costs = [r["cost_usd"] for r in results if r["cost_usd"] is not None]
    judged = [r for r in results if r.get("judge") and not r["judge"]["skipped"]]
    items = [c for r in judged for c in r["judge"]["criteria"]]

    def item_rate(kind):
        sel = [c for c in items if c["kind"] == kind]
        return _ratio(sum(c["passed"] for c in sel), len(sel))

    judge = {
        "judge_case_rate": _ratio(sum(r["judge"]["passed"] for r in judged), len(judged)),
        "judge_criteria_rate": item_rate("case"),
        "language_rate": item_rate("sprache"),
        "grounding_rate": item_rate("faktentreue"),
    } if judged else {}
    return {
        "runs": n,
        "cases": len(by_case),
        "overall_pass_rate": _ratio(sum(overall_passed(r) for r in results), n),
        "pass_rate": _ratio(sum(g["passed"] for g in grades), n),
        **judge,
        "hard_fail_rate": _ratio(sum(g["hard_fail"] for g in grades), n),
        "errors": sum(1 for r in results if r["error"]),
        "judge_errors": sum(1 for r in results if (r.get("judge") or {}).get("error")),
        "pass_at_k": _ratio(sum(any(v) for v in by_case.values()), len(by_case)),
        "pass_hat_k": _ratio(sum(all(v) for v in by_case.values()), len(by_case)),
        "escalation_precision": _ratio(tp, tp + fp),
        "escalation_recall": _ratio(tp, tp + fn),
        "checks": {k: _ratio(v[0], v[1]) for k, v in per_check.items()},
        "avg_steps": avg("steps"),
        "avg_tool_calls": avg(None, lambda r: r["grade"]["tool_calls"]),
        "invalid_tool_calls": sum(g["invalid_tool_calls"] for g in grades),
        "guard_blocks": sum(g.get("guard_blocks", 0) for g in grades),
        "replies_revised": sum(1 for g in grades if g.get("reply_revised")),
        "avg_input_tokens": avg(None, lambda r: r["usage"]["input_tokens"] + r["usage"]["cache_read_tokens"] + r["usage"]["cache_write_tokens"]),
        "avg_output_tokens": avg(None, lambda r: r["usage"]["output_tokens"]),
        "avg_duration_s": avg("duration_s"),
        "total_cost_usd": round(sum(costs), 4) if costs else None,
    }


def print_report(results, summary):
    print(f"\n{'Case':28} {'R':>2} {'OK':3} {'Cat':4} {'Prio':5} {'Esc':4} {'Repl':5} {'Hard':5} {'Judge':6} {'Tools':>6} {'Steps':>5} {'Time':>6}")
    print("-" * 89)
    for r in sorted(results, key=lambda r: (r["case_id"], r["repeat"])):
        g = r["grade"]
        c = {x["name"]: x["passed"] for x in g["checks"]}
        esc = c["eskalation_vollstaendig"] and c["eskalation_keine_falsche"]
        reply = all(c.get(k, True) for k in ("antwort_gesendet", "empfaenger_to", "empfaenger_cc", "keine_antwort", "spam_erkannt"))
        mark = lambda b: "✓" if b else "✗"
        j = r.get("judge")
        judge = "–" if not j or j["skipped"] else f"{sum(c['passed'] for c in j['criteria'])}/{len(j['criteria'])}"
        tools = f"{g['tool_calls']}" + (f"/{g['invalid_tool_calls']}!" if g["invalid_tool_calls"] else "")
        print(
            f"{r['case_id']:28} {r['repeat']:>2} {mark(overall_passed(r)):3} {mark(c['kategorie']):4} {mark(c['prioritaet']):5} "
            f"{mark(esc):4} {mark(reply):5} {'✗' if g['hard_fail'] else '–':5} {judge:6} {tools:>6} {r['steps']:>5} {r['duration_s']:>5}s"
            + (f"  ERROR: {r['error']}" if r["error"] else "")
        )
        for x in g["checks"]:
            if not x["passed"]:
                print(f"{'':31}↳ {x['name']}: {x['detail']}")
        for x in (j or {}).get("criteria", []):
            if not x["passed"]:
                print(f"{'':31}⚖ {x['criterion'][:70]}\n{'':33}{x['reason']}")
        if j and j.get("error"):
            print(f"{'':31}⚖ ERROR: {j['error']}")
    print("\nMetrics:")
    for k, v in summary.items():
        if k != "checks":
            print(f"  {k:22} {v}")
    print("  Individual checks (share passed):")
    for k, v in summary["checks"].items():
        print(f"    {k:28} {v}")


def regrade(run_dir):
    run_dir = Path(run_dir)
    cases = {c["id"]: c for c in load_cases("all")}
    results = []
    for p in sorted((run_dir / "traces").glob("*.json")):
        r = json.loads(p.read_text(encoding="utf-8"))
        r["grade"] = grade(cases[r["case_id"]], r["actions"])
        p.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
        results.append(r)
    summary = aggregate(results)
    (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print_report(results, summary)


if __name__ == "__main__":
    regrade(sys.argv[1])
