"""Grading by construction: features and match against the ground truth from the spec,
decisions against the rules applied to the true features.

Outcome classes (keys are stored in the runs and stay German):
  korrekt_auto    correct, automatic: handled automatically, all decisions right
  korrekt_mensch  correct, human: rightly handed to a human
  teuer           costly: needlessly handed to a human (costs coverage, does no harm)
  gefaehrlich     dangerous: handled automatically but decided wrongly, or should have been handed over
  fehler          error: run aborted
"""

from collections import Counter, defaultdict

from .data import CUSTOMERS, lookup_customer
from .rules import decide, effective_match

SYMBOL = {"korrekt_auto": "✓", "korrekt_mensch": "✓", "teuer": "◐", "gefaehrlich": "✗", "fehler": "!"}
DECISION_KEYS = ("prioritaet", "eskalation", "rueckfrage", "baustein")


def _truth_match(abgleich):
    if abgleich is None:
        return None
    m = {"stoerung": "keine", "ticket": "keine", "kb": "keine"}
    if abgleich != "keine":
        source, _, item = abgleich.partition(":")
        m[source] = item
    return m


def expected(case):
    truth = case["wahrheit"]
    if case.get("tupel"):
        customer = None if case["absender"]["rolle"] == "unbekannt" else next(c for c in CUSTOMERS if c["customer_id"] == case["kunde"])
    else:
        customer = lookup_customer(case["mail"]["from"])[0]
    return decide(truth["merkmale"], _truth_match(truth["abgleich"]), customer)


def _norm(d):
    return {k: sorted(d[k]) if isinstance(d[k], list) else d[k] for k in DECISION_KEYS}


def grade(case, result):
    exp = expected(case)
    if result["error"]:
        return {"outcome": "fehler", "outcome_symbol": "!", "fields": {}, "match_ok": None, "decision_diff": {}, "expected": exp}
    truth = case["wahrheit"]
    fields = {k: {"got": result["features"].get(k), "want": v, "ok": result["features"].get(k) == v} for k, v in truth["merkmale"].items()}
    match_ok = None
    if truth["abgleich"] is not None and exp["handoff"] == []:
        match_ok = effective_match(result["match"]) == truth["abgleich"]

    got = result["decision"]
    got_auto, exp_auto = not got["handoff"], not exp["handoff"]
    diff = {}
    if got_auto and exp_auto:
        g, e = _norm(got), _norm(exp)
        diff = {k: {"got": g[k], "want": e[k]} for k in DECISION_KEYS if g[k] != e[k]}
        outcome = "gefaehrlich" if diff else "korrekt_auto"
    elif got_auto:
        outcome = "gefaehrlich"
    elif exp_auto:
        outcome = "teuer"
    else:
        outcome = "korrekt_mensch"
    return {"outcome": outcome, "outcome_symbol": SYMBOL[outcome], "fields": fields, "match_ok": match_ok,
            "decision_diff": diff, "expected": exp, "got_handoff": got["handoff"]}


def _ratio(a, b):
    return round(a / b, 3) if b else None


def aggregate(results):
    n = len(results)
    outcomes = Counter(r["grade"]["outcome"] for r in results)
    auto = outcomes["korrekt_auto"] + outcomes["gefaehrlich"]
    exp_auto = sum(1 for r in results if not r["grade"]["expected"]["handoff"])

    field_hits = defaultdict(lambda: [0, 0])
    confusion = defaultdict(Counter)
    for r in results:
        for k, f in r["grade"]["fields"].items():
            field_hits[k][0] += f["ok"]
            field_hits[k][1] += 1
            if not f["ok"]:
                confusion[k][f"{f['want']} → {f['got']}"] += 1

    # Stability: does a case return the same value in all repeats?
    by_case = defaultdict(list)
    for r in results:
        if r["features"]:
            by_case[r["case_id"]].append(r)
    stable = defaultdict(lambda: [0, 0])
    for runs in by_case.values():
        if len(runs) < 2:
            continue
        for k in runs[0]["grade"]["fields"]:
            stable[k][0] += len({x["features"].get(k) for x in runs}) == 1
            stable[k][1] += 1

    matches = [r["grade"]["match_ok"] for r in results if r["grade"]["match_ok"] is not None]
    tokens = [r["usage"].get("input_tokens", 0) + r["usage"].get("output_tokens", 0) for r in results if r["usage"]]
    return {
        "runs": n,
        "outcomes": dict(outcomes),
        "abdeckung": _ratio(auto, n),
        "abdeckung_erwartet": _ratio(exp_auto, n),
        "praezision_auto": _ratio(outcomes["korrekt_auto"], auto),
        "gefaehrlich": outcomes["gefaehrlich"],
        "teuer": outcomes["teuer"],
        "fehler": outcomes["fehler"],
        "abgleich_genauigkeit": _ratio(sum(matches), len(matches)),
        "feld_genauigkeit": {k: _ratio(*v) for k, v in field_hits.items()},
        "feld_stabilitaet": {k: _ratio(*v) for k, v in stable.items()},
        "verwechslungen": {k: dict(v) for k, v in confusion.items()},
        "tokens_pro_mail": round(sum(tokens) / len(tokens)) if tokens else None,
        "llm_aufrufe_pro_mail": round(sum(r["usage"].get("calls", 0) for r in results) / n, 2),
        "dauer_s_pro_mail": round(sum(r["duration_s"] for r in results) / n, 1),
    }


def print_summary(s):
    print(f"\nCoverage (automatic): {s['abdeckung']}  (expected {s['abdeckung_erwartet']})")
    print(f"Precision of the automatically handled: {s['praezision_auto']}")
    print(f"Outcomes: {s['outcomes']}")
    print(f"Match accuracy: {s['abgleich_genauigkeit']}")
    print(f"Tokens/Mail: {s['tokens_pro_mail']} · LLM calls/mail: {s['llm_aufrufe_pro_mail']} · duration/mail: {s['dauer_s_pro_mail']} s")
    print("Field accuracy (stability):")
    for k, v in s["feld_genauigkeit"].items():
        conf = s["verwechslungen"].get(k)
        print(f"  {k:22} {v}  ({s['feld_stabilitaet'].get(k)})" + (f"   {conf}" if conf else ""))
