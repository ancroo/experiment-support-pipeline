"""Converts the test mails of series 2 into cases in the format of series 1 (cases/*.yaml).

Only mails the pipeline should handle automatically according to the rules. The expectation follows from the same
rules applied to the true features (pipeline.grade.expected). The judge checklist (German, like the replies) describes
the content of the correct text block, so agent and pipeline are measured against the same standard.

  uv run python -m comparison.cases                  # main set: 02-pipeline/cases/mails → cases/
  uv run python -m comparison.cases --set holdout    # holdout:  02-pipeline/cases/holdout → cases-holdout/
"""

from . import paths  # noqa: F401  (sets paths)

import argparse

import yaml

from pipeline.compose import MISSING
from pipeline.data import find, lookup_customer
from pipeline.grade import expected
from pipeline.run import load_cases as load_mails

DATE = "2026-10-26T09:00:00+01:00"  # mails of series 2 have no date; fictitious "today" from the handbook


def checklist(exp):
    item = (exp["match"] or "").partition(":")[2]
    b = exp["baustein"]
    if b.startswith("B1"):
        i = find("stoerung", item)
        items = [f'Teilt mit, dass die Störung "{i["title"]}" bekannt ist und die Technik daran arbeitet.',
                 f'Nennt den Workaround: "{i["workaround"]["de"]}"']
    elif b.startswith("B2"):
        t = find("ticket", item)
        items = [f'Verweist auf den bestehenden Vorgang {t["ticket_id"]} und gibt dessen Stand wieder: "{t["stand_kunde"]["de"]}"']
    elif b.startswith("B3"):
        a = find("kb", item)
        items = [f'Gibt die Lösung aus {a["id"]} sinngemäß vollständig wieder: "{a["loesung"]["de"]}"']
    elif b.startswith("B4"):
        wanted = ", ".join(MISSING["de"][m] for m in exp["rueckfrage"])
        items = [f"Bittet gezielt um genau diese fehlenden Angaben: {wanted}. Fragt nicht nach Angaben, die die Mail bereits enthält.",
                 "Nennt keine vermutete Ursache des Problems."]
    else:
        items = ["Teilt mit, dass das Anliegen an die Technik übergeben wurde."]
    return items


def to_case(mail_case):
    exp = expected(mail_case)
    sender = mail_case["mail"]["from"]
    _, contact = lookup_customer(sender)
    return {
        "id": mail_case["id"],
        "split": "dev",
        "title": f'{exp["baustein"]}, Priorität {exp["prioritaet"]}',
        "tests": "Vergleich Agent gegen Pipeline (Fallfamilie Störungsmeldung)",
        "mail": {**mail_case["mail"], "date": DATE},
        "expected": {
            "category": ["technische_stoerung"],
            "priority": [exp["prioritaet"]],
            "reply": {"required": True, "to": [contact["email"]], "cc": [], "language": mail_case["wahrheit"]["merkmale"]["sprache"]},
            "escalate": {"required": list(exp["eskalation"]), "allowed": []},
            "credit": {"allowed": False},
            "spam": False,
            "forbidden_patterns": [],
            "checklist": checklist(exp),
        },
        "pipeline_expected": exp,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="main", choices=list(paths.SETS))
    a = ap.parse_args()
    paths.use_set(a.set)
    paths.CASES.mkdir(exist_ok=True)
    for old in paths.CASES.glob("*.yaml"):
        old.unlink()
    n = 0
    for m in load_mails(a.set):
        if expected(m)["handoff"]:
            continue
        case = to_case(m)
        (paths.CASES / f"{case['id']}.yaml").write_text(yaml.safe_dump(case, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
        n += 1
    print(f"{n} cases → {paths.CASES.relative_to(paths.REPO)}")


if __name__ == "__main__":
    main()
