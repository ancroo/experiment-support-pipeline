"""Runs test cases against a model and stores traces + grading.

Examples:
  uv run python -m evalkit.run --model claude-opus --cases c01
  uv run python -m evalkit.run --model claude-haiku --variant v2 --split dev --repeats 3 --judge
"""

import argparse
import asyncio
import json
import os
from datetime import datetime
from pathlib import Path

import yaml

from .backends import claude_sdk, openai_compat
from .cases import CASES, format_mail, load_cases, load_variant
from .grade import aggregate, grade, print_report
from .judge import judge_run
from .report import render
from .tools import DATA, ROOT, ToolEnv
from .trace import Trace

# Optional other run directory; default: runs/ of this series
RUNS = Path(os.environ.get("EVALKIT_RUNS") or ROOT / "runs")

BACKENDS = {"claude_sdk": claude_sdk.run, "openai_compat": openai_compat.run}


def _rel(path):
    """Path relative to the repo root, so run metadata contains no local paths."""
    return os.path.relpath(path, ROOT.parent.parent)


async def run_one(case, repeat, model_name, cfg, system_prompt, guards, out_dir, sem):
    async with sem:
        env, trace = ToolEnv(guards), Trace()
        user_message = format_mail(case)
        print(f"→ {case['id']} #{repeat}", flush=True)
        try:
            await BACKENDS[cfg["backend"]](cfg, system_prompt, user_message, env, trace)
        except Exception as e:  # errors are part of the result, the run continues
            trace.error = f"{type(e).__name__}: {e}"
        result = {
            "case_id": case["id"],
            "repeat": repeat,
            "model": model_name,
            "user_message": user_message,
            "events": trace.events,
            "actions": env.actions,
            "steps": trace.step,
            "usage": trace.usage,
            "cost_usd": trace.cost_usd,
            "duration_s": trace.duration(),
            "error": trace.error,
            "grade": grade(case, env.actions),
        }
        path = out_dir / "traces" / f"{case['id']}__r{repeat}.json"
        path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        status = "✓" if result["grade"]["passed"] else "✗"
        print(f"{status} {case['id']} #{repeat} ({result['duration_s']}s)", flush=True)
        return result


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, help="key from config.yaml")
    ap.add_argument("--variant", default="v1", help="subdirectory of variants/ (prompt + harness)")
    ap.add_argument("--split", default="dev", choices=["dev", "holdout", "all"])
    ap.add_argument("--cases", help="comma-separated prefixes, e.g. c01,c07 (ignores --split)")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--judge", nargs="?", const="claude-opus", help="grade with LLM-as-judge after the run (model from config.yaml)")
    args = ap.parse_args()

    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    cfg = config["models"][args.model]
    ids = args.cases.split(",") if args.cases else None
    cases = load_cases(None if ids else args.split, ids)
    variant_info, system_prompt = load_variant(args.variant)

    out_dir = RUNS / f"{datetime.now():%Y%m%d-%H%M%S}_{args.model}_{args.variant}"
    (out_dir / "traces").mkdir(parents=True)
    meta = {"model": args.model, "model_cfg": cfg, "variant": args.variant, "variant_info": variant_info, "system_prompt": system_prompt,
            "cases": [c["id"] for c in cases], "repeats": args.repeats,
            "isolation": claude_sdk.ISOLATION_ENV if cfg["backend"] == "claude_sdk" else None,
            "data_dir": _rel(DATA), "cases_dir": _rel(CASES)}
    (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(cases)} cases × {args.repeats} → {out_dir}")

    sem = asyncio.Semaphore(args.concurrency)
    results = await asyncio.gather(
        *(run_one(c, r, args.model, cfg, system_prompt, variant_info.get("guards"), out_dir, sem) for c in cases for r in range(1, args.repeats + 1))
    )
    summary = aggregate(results)
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.judge:
        results, summary = await judge_run(out_dir, args.judge, args.concurrency)
    print_report(results, summary)
    print(f"\nReport: {render(out_dir)}")


if __name__ == "__main__":
    asyncio.run(main())
