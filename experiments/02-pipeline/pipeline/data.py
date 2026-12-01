"""Test data of series 2 and deterministic data access (customer, candidates, KB search)."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def _load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def _parse_kb(path):
    text = path.read_text(encoding="utf-8")
    sections = dict(re.findall(r"^## (\w+)\n(.*?)(?=^## |\Z)", text, flags=re.S | re.M))
    return {
        "id": path.stem,
        "title": text.splitlines()[0].lstrip("# ").strip(),
        "text": text,
        "problem": sections.get("Problem", "").strip(),
        "loesung": {"de": sections.get("Lösung", "").strip(), "en": sections.get("Solution", sections.get("Lösung", "")).strip()},
    }


CUSTOMERS = _load("customers.json")
TICKETS = _load("tickets.json")
STATUS = _load("system_status.json")
KB = [_parse_kb(p) for p in sorted((DATA / "kb").glob("KB-*.md"))]


def email_address(raw):
    m = re.search(r"<([^>]+)>", raw)
    return (m.group(1) if m else raw).strip().lower()


def lookup_customer(sender):
    """Returns (customer, contact), or (None, None) if the sender is not a registered contact."""
    addr = email_address(sender)
    for c in CUSTOMERS:
        for contact in c["contacts"]:
            if contact["email"] == addr:
                return c, contact
    return None, None


def search_kb(query, k=3):
    terms = {w[:6] for w in re.findall(r"\w+", query.lower()) if len(w) >= 3}
    scored = sorted(((sum(t in a["text"].lower() for t in terms), a) for a in KB), key=lambda x: -x[0])
    return [a for score, a in scored[:k] if score > 0]


def candidates(customer, query):
    """Candidates for matching: active incidents of the product, open tickets of the customer, top 3 KB articles."""
    return {
        "stoerung": [i for i in STATUS["active"] if i["product"] == customer["product"]],
        "ticket": [t for t in TICKETS if t["customer_id"] == customer["customer_id"] and t["status"] == "offen"],
        "kb": search_kb(query),
    }


def find(source, item_id):
    pool = {"stoerung": STATUS["active"], "ticket": TICKETS, "kb": KB}[source]
    key = {"stoerung": "incident_id", "ticket": "ticket_id", "kb": "id"}[source]
    return next((x for x in pool if x[key] == item_id), None)
