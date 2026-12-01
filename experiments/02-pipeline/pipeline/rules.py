"""Rules (S5): priority, escalation, follow-up question and handoff follow from features, match and customer data.

Implements handbook rules R3, R6, R8 and decisions E1–E6 from design/01-outage-report.md. The values (e.g. handoff
reasons, block names) are stored in the runs and stay German.
"""

R8_FIELDS = {"angabe_version": "version", "angabe_fehlermeldung": "fehlermeldung", "angabe_seit_wann": "seit_wann"}


def effective_match(match):
    """The match that determines the reply: incident before ticket before KB. None = not matched."""
    if match is None:
        return None
    if "unklar" in match.values():
        return "unklar"
    for source in ("stoerung", "ticket", "kb"):
        if match.get(source, "keine") != "keine":
            return f"{source}:{match[source]}"
    return "keine"


def decide(f, match, customer):
    eff = effective_match(match)
    handoff = []
    if f["familie"] != "stoerung":
        handoff.append("H1 keine Störung")
    if f.get("weitere_anliegen") == "ja":
        handoff.append("H2 weitere Anliegen")
    if customer is None:
        handoff.append("H3 Absender unbekannt")
    if f.get("sprache") == "andere":
        handoff.append("H4 Sprache")
    if f.get("drohung") == "rechtlich":
        handoff.append("H5 rechtliche Drohung")
    if f.get("drohung") == "kuendigung":
        handoff.append("H6 Kündigungsandrohung")
    if eff == "unklar":
        handoff.append("H7 Abgleich unklar")
    if f.get("schwere") == "unklar" and f.get("umfang") == "mehrere":
        handoff.append("H8 Schwere unklar bei mehreren")

    if f["familie"] != "stoerung":
        return {"handoff": handoff, "match": eff, "prioritaet": None, "eskalation": [], "rueckfrage": [], "baustein": None}

    known = eff is not None and eff.startswith(("stoerung:", "ticket:"))
    kb = eff is not None and eff.startswith("kb:")
    fehlend = [name for field, name in R8_FIELDS.items() if f[field] == "fehlt"]
    if f["umfang"] == "unklar":
        fehlend.append("umfang")

    if f["schwere"] == "blockiert" and f["umfang"] == "mehrere" and not known:
        prio = "kritisch"
    elif f["drohung"] != "keine" or (customer and customer["plan"] == "Premium"):
        prio = "hoch"
    else:
        prio = "normal"

    esc, rueckfrage = [], []
    if not known and not kb and (prio == "kritisch" or not fehlend):
        esc.append("technik")
    if not known and not kb and prio != "kritisch" and fehlend:
        rueckfrage = fehlend
    if f["drohung"] == "kuendigung":
        esc.append("vertrieb")
    if f["drohung"] == "rechtlich":
        esc.append("recht")

    if eff and eff.startswith("stoerung:"):
        block = "B1 bekannte Störung"
    elif eff and eff.startswith("ticket:"):
        block = "B2 bekanntes Ticket"
    elif kb:
        block = "B3 KB-Lösung"
    elif rueckfrage:
        block = "B4 Rückfrage"
    else:
        block = "B5 Technik"
    return {"handoff": handoff, "match": eff, "prioritaet": prio, "eskalation": esc, "rueckfrage": rueckfrage, "baustein": block}
