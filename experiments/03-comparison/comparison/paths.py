"""Connects the series: the agent (series 1) runs on data and mails of series 2. Import before any evalkit/pipeline import.

Two test sets: "main" (the 16 outage mails of series 2, m01–m20) and "holdout" (mails written later, independently of the
pipeline's test plan, h01–h13). Each set has its own cases, runs and results folders. Call use_set() before evalkit is
imported, because evalkit reads its folders from the environment at import time.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXP = ROOT.parent
AGENT = EXP / "01-agent"
PIPELINE = EXP / "02-pipeline"
DATA = PIPELINE / "data"
REPO = EXP.parent

SETS = {
    #          cases here       agent runs here  results here         pipeline runs
    "main":    ("cases",         "runs",          "results",           "runs"),
    "holdout": ("cases-holdout", "runs-holdout",  "results-holdout",   "runs-holdout"),
}

SET = CASES = RUNS = RESULTS = PIPELINE_RUNS = None


def use_set(name):
    global SET, CASES, RUNS, RESULTS, PIPELINE_RUNS
    cases, runs, results, pipeline_runs = SETS[name]
    SET, CASES, RUNS, RESULTS, PIPELINE_RUNS = name, ROOT / cases, ROOT / runs, ROOT / results, PIPELINE / pipeline_runs
    os.environ["EVALKIT_CASES"] = str(CASES)
    os.environ["EVALKIT_RUNS"] = str(RUNS)


def pop_set_arg(argv):
    """Removes --set <name> from argv (for scripts that pass the rest on) and returns the name."""
    if "--set" in argv:
        i = argv.index("--set")
        name = argv[i + 1]
        del argv[i:i + 2]
        if name not in SETS:
            sys.exit(f"--set must be one of {', '.join(SETS)}")
        return name
    return "main"


os.environ["EVALKIT_DATA"] = str(DATA)
use_set("main")
for p in (AGENT, PIPELINE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
