"""Runs the pipeline on all test mails, logs every step and grades by construction.

  uv run python -m pipeline.run --model claude-haiku --repeats 3                  # cases/mails → runs/
  uv run python -m pipeline.run --model claude-haiku --repeats 3 --set holdout    # cases/holdout → runs-holdout/
"""

import argparse
import asyncio
import json
from datetime import datetime

import yaml

from . import steps
from .compose import blocks, compose
from .data import ROOT, candidates, lookup_customer
from .grade import aggregate, grade, print_summary
from .llm import ISOLATION_ENV, complete_json
from .rules import decide


async def process(case, cfg):
    mail, trace = case["mail"], []
    usage = {"input_tokens": 0, "output_tokens": 0, "calls": 0}

    async def llm(name, system, prompt, schema):
        r = await complete_json(cfg, system, prompt, schema)
        usage["input_tokens"] += r["usage"].get("input_tokens", 0)
        usage["output_tokens"] += r["usage"].get("output_tokens", 0)
        usage["calls"] += 1
        trace.append({"step": name, "type": "llm", "prompt": prompt, "output": r["data"], "usage": r["usage"], "duration_s": r["duration_s"]})
        return r["data"]

    customer, contact = lookup_customer(mail["from"])
    trace.append({"step": "S1 Kunde", "type": "code", "output": {"kunde": customer and customer["customer_id"],
                                                                 "rolle": contact and contact["role"], "tarif": customer and customer["plan"]}})
    features = await llm("S2 Extraktion", steps.EXTRACT_SYSTEM, steps.extract_prompt(mail), steps.EXTRACT_SCHEMA)

    match = None
    if features["familie"] == "stoerung" and customer:
        cands = candidates(customer, f"{mail['subject']} {features['symptom']}")
        trace.append({"step": "S3 Kandidaten", "type": "code", "output": {
            "stoerung": [i["incident_id"] for i in cands["stoerung"]], "ticket": [t["ticket_id"] for t in cands["ticket"]],
            "kb": [a["id"] for a in cands["kb"]]}})
        match = await llm("S4 Abgleich", steps.MATCH_SYSTEM, steps.match_prompt(mail, features["symptom"], cands), steps.match_schema(cands))

    decision = decide(features, match, customer)
    trace.append({"step": "S5 Regeln", "type": "code", "output": decision})

    reply = None
    if not decision["handoff"]:
        lang = features["sprache"]
        texts = blocks(decision, customer, lang)
        sentence = (await llm("S6 Freier Satz", steps.SENTENCE_SYSTEM, steps.sentence_prompt(mail, lang, texts), steps.SENTENCE_SCHEMA))["satz"]
        reply = compose(sentence, texts, contact, lang)
        trace.append({"step": "S7 Antwort", "type": "code", "output": reply})
    return {"features": features, "match": match, "decision": decision, "reply": reply, "trace": trace, "usage": usage}


async def run_one(case, repeat, cfg, out_dir, sem):
    async with sem:
        start = datetime.now()
        try:
            result = await process(case, cfg)
            result["error"] = None
        except Exception as e:  # errors are part of the result, the run continues
            result = {"features": None, "match": None, "decision": None, "reply": None, "trace": [], "usage": {}, "error": f"{type(e).__name__}: {e}"}
        result.update({"case_id": case["id"], "repeat": repeat, "duration_s": round((datetime.now() - start).total_seconds(), 2)})
        result["grade"] = grade(case, result)
        (out_dir / "traces" / f"{case['id']}__r{repeat}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{result['grade']['outcome_symbol']} {case['id']} #{repeat}", flush=True)
        return result


# Test sets: folder with the mails and folder for the runs. Separate run folders, so a holdout run never counts as
# the latest run of the main set.
SETS = {"main": ("mails", "runs"), "holdout": ("holdout", "runs-holdout")}


def load_cases(case_set="main"):
    return [yaml.safe_load(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "cases" / SETS[case_set][0]).glob("*.yaml"))]


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--cases", help="comma-separated prefixes, e.g. m01,m05")
    ap.add_argument("--set", default="main", choices=list(SETS), help="test set (default: main)")
    a = ap.parse_args()

    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))["models"][a.model]
    cases = load_cases(a.set)
    if a.cases:
        cases = [c for c in cases if any(c["id"].startswith(x) for x in a.cases.split(","))]
    out_dir = ROOT / SETS[a.set][1] / f"{datetime.now():%Y%m%d-%H%M%S}_{a.model}"
    (out_dir / "traces").mkdir(parents=True)
    meta = {"model": a.model, "model_cfg": cfg, "set": a.set, "repeats": a.repeats, "cases": [c["id"] for c in cases],
            "isolation": ISOLATION_ENV if cfg["backend"] == "claude_sdk" else None,
            "prompts": {"extraktion": steps.EXTRACT_SYSTEM, "abgleich": steps.MATCH_SYSTEM, "freier_satz": steps.SENTENCE_SYSTEM}}
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(cases)} Mails × {a.repeats} → {out_dir.relative_to(ROOT)}")

    sem = asyncio.Semaphore(a.concurrency)
    results = await asyncio.gather(*(run_one(c, r, cfg, out_dir, sem) for c in cases for r in range(1, a.repeats + 1)))
    summary = aggregate(results)
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print_summary(summary)


if __name__ == "__main__":
    asyncio.run(main())
