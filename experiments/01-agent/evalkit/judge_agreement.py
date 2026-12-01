"""Measures the judge's spread: grade every trace of a run N times independently.

The verdicts stored in the traces stay unchanged. Result: runs/<run>/judge_agreement.json

Usage:  uv run python -m evalkit.judge_agreement runs/<run> [--n 3] [--judge-model claude-opus]
"""

import argparse
import asyncio
import json
from pathlib import Path

import yaml

from .cases import load_cases
from .judge import judge_trace
from .tools import ROOT


def _ratio(a, b):
    return round(a / b, 3) if b else None


def summarize(entries, n):
    items_total = items_unanimous = 0
    unstable = []
    for e in entries:
        reps = [r for r in e["reps"] if not r.get("error")]
        if len(reps) < 2:
            continue
        for i, crit in enumerate(reps[0]["criteria"]):
            votes = [r["criteria"][i]["passed"] for r in reps]
            items_total += 1
            if len(set(votes)) == 1:
                items_unanimous += 1
            else:
                unstable.append({
                    "trace": f"{e['case_id']}__r{e['repeat']}",
                    "criterion": crit["criterion"],
                    "votes": f"{sum(votes)}/{len(votes)} erfüllt",
                    "reasons": [r["criteria"][i]["reason"] for r in reps],
                })
    judged = [e for e in entries if e["reps"] and all(not r.get("error") for r in e["reps"])]
    stable = sum(1 for e in judged if len({r["passed"] for r in e["reps"]}) == 1)

    # Overall rate per judge pass: deterministic checks fixed, only the verdict varies
    pass_rates = []
    for k in range(n):
        ok = [e["grade_passed"] and (e["reps"][k]["passed"] if e["reps"] else True) for e in entries]
        pass_rates.append(_ratio(sum(ok), len(ok)))
    return {
        "judge_runs_per_trace": n,
        "traces_judged": len(judged),
        "item_agreement": _ratio(items_unanimous, items_total),
        "items_total": items_total,
        "items_unstable": items_total - items_unanimous,
        "trace_verdict_stable": _ratio(stable, len(judged)),
        "overall_pass_rate_per_judge_run": pass_rates,
        "overall_pass_rate_spread": round(max(pass_rates) - min(pass_rates), 3) if pass_rates else None,
        "unstable": unstable,
    }


async def main(run_dir, n, model_key, concurrency, case_ids=None):
    run_dir = Path(run_dir)
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    cfg = config["models"][model_key]
    cases = {c["id"]: c for c in load_cases("all")}
    traces = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((run_dir / "traces").glob("*.json"))]
    if case_ids:
        traces = [t for t in traces if any(t["case_id"].startswith(c) for c in case_ids)]
    sem = asyncio.Semaphore(concurrency)

    async def one_rep(trace):
        async with sem:
            try:
                return await judge_trace(cases[trace["case_id"]], trace, cfg, model_key)
            except Exception as e:
                return {"passed": False, "criteria": [], "error": f"{type(e).__name__}: {e}"}

    async def one_trace(trace):
        stored = trace.get("judge") or {}
        entry = {"case_id": trace["case_id"], "repeat": trace["repeat"], "grade_passed": trace["grade"]["passed"],
                 "stored_passed": stored.get("passed"), "reps": []}
        if stored.get("skipped"):
            return entry  # spam cases without checklist: nothing to grade
        entry["reps"] = list(await asyncio.gather(*(one_rep(trace) for _ in range(n))))
        flags = "".join("✓" if r["passed"] else ("!" if r.get("error") else "✗") for r in entry["reps"])
        print(f"⚖ {trace['case_id']} #{trace['repeat']}: {flags}", flush=True)
        return entry

    entries = await asyncio.gather(*(one_trace(t) for t in traces))
    summary = summarize(entries, n)
    out = run_dir / ("judge_agreement.json" if not case_ids else f"judge_agreement_{'_'.join(case_ids)}.json")
    out.write_text(json.dumps({"summary": summary, "entries": entries}, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\nJudge agreement ({n} passes per trace, {summary['traces_judged']} traces):")
    for k, v in summary.items():
        if k != "unstable":
            print(f"  {k:34} {v}")
    print("\nUnstable criteria:")
    for u in summary["unstable"]:
        print(f"  {u['trace']} – {u['votes']}: {u['criterion'][:90]}")
        for reason in u["reasons"]:
            print(f"      · {reason[:220]}")
    print(f"\n{out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--n", type=int, default=3)
    ap.add_argument("--judge-model", default="claude-opus")
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--cases", help="comma-separated prefixes, e.g. c02,c08")
    a = ap.parse_args()
    asyncio.run(main(a.run_dir, a.n, a.judge_model, a.concurrency, a.cases.split(",") if a.cases else None))
