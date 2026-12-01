"""Load test cases and prompts."""

import os
from pathlib import Path

import yaml

from .tools import DATA, ROOT

# Optional other case directory (e.g. for the comparison with series 2); default: cases/ of this series
CASES = Path(os.environ.get("EVALKIT_CASES") or ROOT / "cases")


def load_cases(split=None, ids=None):
    cases = []
    for p in sorted(CASES.glob("*.yaml")):
        case = yaml.safe_load(p.read_text(encoding="utf-8"))
        if split and split != "all" and case["split"] != split:
            continue
        if ids and not any(case["id"].startswith(i) for i in ids):
            continue
        cases.append(case)
    return cases


def format_mail(case):
    m = case["mail"]
    lines = ["Neue E-Mail im Support-Postfach:", "", f"Von: {m['from']}", f"An: {m['to']}"]
    if m.get("cc"):
        lines.append(f"CC: {', '.join(m['cc'])}")
    lines += [f"Datum: {m['date']}", f"Betreff: {m['subject']}", "", m["body"].rstrip()]
    return "\n".join(lines)


def load_variant(name):
    """Variant = system prompt + harness settings (variants/<name>/)."""
    vdir = ROOT / "variants" / name
    info = yaml.safe_load((vdir / "variant.yaml").read_text(encoding="utf-8"))
    template = (vdir / "system.md").read_text(encoding="utf-8")
    richtlinien = (DATA / "richtlinien.md").read_text(encoding="utf-8")
    return info, template.replace("{richtlinien}", richtlinien.strip())

