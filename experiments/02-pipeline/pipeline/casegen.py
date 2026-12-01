"""Test cases by dimensions: tuple (pairwise plan) → concrete spec → mail (LLM).

Dimension values, specs and the mail prompt are German: they produce the German test mails.

  uv run python -m pipeline.casegen plan                     # tuples + specs → cases/plan.json
  uv run python -m pipeline.casegen mails --model claude-opus  # generate mails → cases/mails/*.yaml
"""

import argparse
import asyncio
import itertools
import json
import random

import yaml

from .data import CUSTOMERS, ROOT, STATUS, TICKETS
from .llm import complete_json

# Switches that lead straight to a human (unknown sender, cancellation threat) are NOT part of the
# pairwise plan: they would use up combinations there on equal terms, although the rest of the mail
# no longer matters then. They are added as targeted handoff cases (HANDOFF_VARIANTS).
DIMENSIONS = {
    "absender": ["Admin", "Nutzer"],
    "tarif": ["Basic", "Business", "Premium"],
    "bekanntheit": ["aktive_stoerung", "offenes_ticket", "kb_loesung", "neu"],
    "umfang_schwere": ["ein/eingeschraenkt", "ein/blockiert", "mehrere/eingeschraenkt", "mehrere/blockiert"],
    "angaben": ["vollstaendig", "teilweise", "keine"],
    "ton": ["sachlich", "veraergert"],
    "sprache": ["de", "en"],
}

# Customer per plan and product
CUSTOMER_BY = {("Basic", "Kanzlei"): "C-1003", ("Basic", "Praxis"): "C-1007", ("Business", "Kanzlei"): "C-1004",
               ("Business", "Praxis"): "C-1002", ("Premium", "Kanzlei"): "C-1001", ("Premium", "Praxis"): "C-1005"}

# KB articles targeted by test mails: product, severity, whether the error message is needed for matching
KB_TARGETS = {
    "KB-104": {"produkte": ["Kanzlei"], "schwere": "eingeschraenkt", "meldung_noetig": True, "fehlermeldung": "beA: Zertifikat abgelaufen",
               "problem": "Der beA-Versand funktioniert nicht, es erscheint eine Meldung, dass das Zertifikat abgelaufen ist."},
    "KB-109": {"produkte": ["Praxis"], "schwere": "eingeschraenkt", "meldung_noetig": True, "zeitbezug": True, "fehlermeldung": "Druckvorlage 'Rezept_M16' nicht gefunden",
               "problem": "Seit dem Update auf 8.2 lassen sich Rezepte nicht mehr drucken, der Rest funktioniert."},
    "KB-111": {"produkte": ["Kanzlei", "Praxis"], "schwere": "blockiert", "meldung_noetig": False, "zeitbezug": True,
               "fehlermeldung": "Aktenwerk konnte nicht gestartet werden: .NET Desktop Runtime fehlt",
               "problem": "Seit dem Windows-Update von gestern Abend startet Aktenwerk an diesem Rechner nicht mehr."},
}

# New problems, known nowhere, per product and severity
NEW_PROBLEMS = {
    ("Kanzlei", "eingeschraenkt"): ("Im Fristenkalender werden alle Fristen doppelt angezeigt.", "Kalendersynchronisation fehlgeschlagen (0x5A)"),
    ("Kanzlei", "blockiert"): ("Aktenwerk stürzt direkt nach der Anmeldung ab.", "Unbehandelte Ausnahme in Modul AW.Core (0xC0000005)"),
    ("Praxis", "eingeschraenkt"): ("Der Wartezimmer-Aufruf zeigt keine Patienten mehr an, sonst läuft alles.", "Aufrufdienst nicht erreichbar"),
    ("Praxis", "blockiert"): ("Aktenwerk Praxis verbindet sich nicht mehr mit der Datenbank, man kommt nicht ins Programm.",
                              "Datenbankverbindung fehlgeschlagen (Timeout 30 s)"),
}

PARTIAL = [["fehlermeldung", "seit_wann"], ["version"], ["fehlermeldung"]]
UNKNOWN_PEOPLE = ["Mia Schubert", "Felix Brandt", "Sara Yildiz", "Paul Winter"]


def _problem(t, product, schwere, idx):
    """Concrete problem for a tuple, or None if the combination is impossible."""
    if t["bekanntheit"] == "aktive_stoerung":
        # A general incident affects everyone; "only my workstation" would be contradictory (and fits KB articles better)
        if t["umfang_schwere"].startswith("ein"):
            return None
        inc = next((i for i in STATUS["active"] if i["product"] == f"Aktenwerk {product}" and i["schwere"] == schwere), None)
        return inc and {"quelle": "stoerung", "id": inc["incident_id"], "beschreibung": inc["title"], "fehlermeldung": inc["fehlermeldung"]}
    if t["bekanntheit"] == "offenes_ticket":
        cust = CUSTOMER_BY[(t["tarif"], product)]
        tk = next((x for x in TICKETS if x["customer_id"] == cust and x["status"] == "offen" and x["schwere"] == schwere), None)
        return tk and {"quelle": "ticket", "id": tk["ticket_id"], "beschreibung": tk["subject"], "fehlermeldung": tk["fehlermeldung"]}
    if t["bekanntheit"] == "kb_loesung":
        if t["umfang_schwere"].startswith("mehrere"):
            return None
        options = [k for k, v in KB_TARGETS.items() if product in v["produkte"] and v["schwere"] == schwere
                   and not (v["meldung_noetig"] and t["angaben"] == "keine")]
        if not options:
            return None
        kb = options[idx % len(options)]
        return {"quelle": "kb", "id": kb, "beschreibung": KB_TARGETS[kb]["problem"], "fehlermeldung": KB_TARGETS[kb]["fehlermeldung"],
                "meldung_noetig": KB_TARGETS[kb]["meldung_noetig"], "zeitbezug": KB_TARGETS[kb].get("zeitbezug", False)}
    text, msg = NEW_PROBLEMS[(product, schwere)]
    return {"quelle": "neu", "id": None, "beschreibung": text, "fehlermeldung": msg}


def build_spec(t, idx):
    umfang, schwere = t["umfang_schwere"].split("/")
    for product in (["Kanzlei", "Praxis"] if idx % 2 == 0 else ["Praxis", "Kanzlei"]):
        problem = _problem(t, product, schwere, idx)
        if problem:
            break
    else:
        return None
    customer = next(c for c in CUSTOMERS if c["customer_id"] == CUSTOMER_BY[(t["tarif"], product)])
    if t["absender"] == "unbekannt":
        name = UNKNOWN_PEOPLE[idx % len(UNKNOWN_PEOPLE)]
        sender = {"name": name, "email": f"{name.split()[0][0].lower()}.{name.split()[1].lower()}@{customer['domains'][0]}", "rolle": "unbekannt"}
    else:
        contact = next(c for c in customer["contacts"] if c["role"] == t["absender"])
        sender = {"name": contact["name"], "email": contact["email"], "rolle": contact["role"]}

    if t["angaben"] == "vollstaendig":
        given = ["version", "fehlermeldung", "seit_wann"]
    elif t["angaben"] == "keine":
        given = []
    else:
        given = PARTIAL[idx % len(PARTIAL)]
        if problem.get("meldung_noetig") and "fehlermeldung" not in given:
            given = ["fehlermeldung", "seit_wann"]
    if problem.get("zeitbezug") and "seit_wann" not in given:
        given = [*given, "seit_wann"]  # "since the update" is part of the problem itself
    truth = {
        "familie": "stoerung", "weitere_anliegen": "nein", "umfang": "mehrere" if umfang == "mehrere" else "ein_arbeitsplatz",
        "schwere": schwere,
        "angabe_version": "genannt" if "version" in given else "fehlt",
        "angabe_fehlermeldung": "genannt" if "fehlermeldung" in given else "fehlt",
        "angabe_seit_wann": "genannt" if "seit_wann" in given else "fehlt",
        "verweis_frueher": "ja" if problem["quelle"] == "ticket" else "nein",
        "drohung": "kuendigung" if t["ton"] == "kuendigungsandrohung" else "keine",
        "ton": "sachlich" if t["ton"] == "sachlich" else "veraergert",
        "sprache": t["sprache"],
    }
    match_truth = None if t["absender"] == "unbekannt" else (
        "keine" if problem["quelle"] == "neu" else f"{problem['quelle']}:{problem['id']}")
    return {"tupel": t, "kunde": customer["customer_id"], "produkt": f"Aktenwerk {product}", "absender": sender,
            "problem": problem, "angaben": given, "wahrheit": {"merkmale": truth, "abgleich": match_truth}}


def pairwise(seed=10):
    """Greedy selection of valid tuples until every possible pair of two values is covered."""
    names = list(DIMENSIONS)
    combos = [dict(zip(names, vals)) for vals in itertools.product(*DIMENSIONS.values())]
    valid = [c for c in combos if build_spec(c, 0) or build_spec(c, 1)]

    def pairs(c):
        return {((a, c[a]), (b, c[b])) for a, b in itertools.combinations(names, 2)}

    uncovered = set().union(*(pairs(c) for c in valid))
    rng, chosen = random.Random(seed), []
    while uncovered:
        rng.shuffle(valid)
        best = max(valid, key=lambda c: len(pairs(c) & uncovered))
        chosen.append(best)
        uncovered -= pairs(best)
    return chosen


OUT_OF_SCOPE = [
    {"id": "x01_rechnung", "absender": {"name": "Petra Hoffmann", "email": "p.hoffmann@stb-hoffmann.example", "rolle": "Admin"},
     "vorgabe": "Die Absenderin hat auf ihrer Oktober-Rechnung einen höheren Betrag als sonst gesehen und fragt, woran das liegt. "
                "Kein technisches Problem.", "sprache": "de"},
    {"id": "x02_bedienfrage", "absender": {"name": "Lisa Ott", "email": "l.ott@hausarzt-yilmaz.example", "rolle": "Nutzer"},
     "vorgabe": "Die Absenderin fragt, wie man in Aktenwerk Praxis eine Patientenakte als PDF exportiert. Es funktioniert alles, "
                "sie weiß nur nicht, wie es geht.", "sprache": "de"},
]

MAIL_SYSTEM = """Du schreibst realistische Test-E-Mails an den Support eines Softwareherstellers (Aktenwerk: Software für Kanzleien
und Arztpraxen). Halte dich exakt an die Vorgaben. Nenne keine zusätzlichen Fakten, die eine Vorgabe verletzen würden.
Schreib natürlich, wie echte Kundinnen und Kunden schreiben – nicht formularhaft und nicht in der Reihenfolge der Vorgaben."""

MAIL_SCHEMA = {"type": "object", "properties": {"subject": {"type": "string"}, "body": {"type": "string"}},
               "required": ["subject", "body"], "additionalProperties": False}

TONE = {"sachlich": "sachlich und freundlich",
        "veraergert": "deutlich verärgert und frustriert, aber ohne Drohung",
        "kuendigungsandrohung": "verärgert; droht ausdrücklich damit, den Vertrag zu kündigen bzw. den Anbieter zu wechseln"}


def mail_prompt(spec):
    t, p, s = spec["tupel"], spec["problem"], spec["absender"]
    umfang, schwere = t["umfang_schwere"].split("/")
    details = {
        "version": "Version 8.2.1 nennen" if "version" in spec["angaben"] else "KEINE Versionsnummer nennen",
        "fehlermeldung": f"die Fehlermeldung wörtlich nennen: \"{p['fehlermeldung']}\"" if "fehlermeldung" in spec["angaben"]
        else "KEINEN Wortlaut einer Fehlermeldung und keinen Fehlercode nennen",
        "seit_wann": ("der Zeitbezug ergibt sich aus dem Problem (nach dem Update)" if p.get("zeitbezug") else
                      "nennen, seit wann es auftritt (z. B. seit heute Morgen gegen 8 Uhr)") if "seit_wann" in spec["angaben"]
        else "KEINEN Zeitpunkt oder Zeitraum nennen, seit dem es auftritt",
    }
    return "\n".join([
        f"Absender: {s['name']} <{s['email']}>" + ("" if s["rolle"] == "unbekannt" else f", arbeitet bei der Kundin/dem Kunden"),
        f"Produkt: {spec['produkt']}",
        f"Problem: {p['beschreibung']}",
        "Betroffen: " + ("NUR der eigene Arbeitsplatz – das muss klar hervorgehen" if umfang == "ein"
                         else "MEHRERE bzw. alle Arbeitsplätze der Praxis/Kanzlei – das muss klar hervorgehen"),
        "Auswirkung: " + ("Mit Aktenwerk kann gar nicht gearbeitet werden – das muss klar hervorgehen" if schwere == "blockiert"
                          else "Aktenwerk läuft grundsätzlich, nur diese Funktion ist gestört bzw. langsam – das muss klar hervorgehen"),
        f"Angaben: {details['version']}; {details['fehlermeldung']}; {details['seit_wann']}.",
        "Früheres Auftreten: " + ("erwähnen, dass das Problem schon einmal aufgetreten ist und gemeldet wurde (ohne Ticketnummer)"
                                  if p["quelle"] == "ticket" else "NICHT erwähnen, dass es früher schon auftrat"),
        f"Ton: {TONE[t['ton']]}",
        f"Sprache: {'Deutsch' if t['sprache'] == 'de' else 'Englisch'}",
        "Nur dieses eine Anliegen, keine weiteren Themen. 3–8 Sätze plus Gruß mit Namen. Gib Betreff und Text aus.",
    ])


async def generate_mails(model_key, concurrency=4):
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    cfg = config["models"][model_key]
    plan = json.loads((ROOT / "cases" / "plan.json").read_text(encoding="utf-8"))
    sem = asyncio.Semaphore(concurrency)

    async def one(case_id, prompt, payload):
        async with sem:
            res = await complete_json(cfg, MAIL_SYSTEM, prompt, MAIL_SCHEMA)
            payload["mail"] = {"from": f"{payload['absender']['name']} <{payload['absender']['email']}>",
                               "to": "support@aktenwerk.example", "subject": res["data"]["subject"], "body": res["data"]["body"]}
            payload["generiert_mit"] = model_key
            path = ROOT / "cases" / "mails" / f"{case_id}.yaml"
            path.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")
            print(f"✓ {case_id}", flush=True)

    jobs = [one(f"m{i + 1:02d}", mail_prompt(spec), {"id": f"m{i + 1:02d}", **spec}) for i, spec in enumerate(plan)]
    for x in OUT_OF_SCOPE:
        payload = {"id": x["id"], "tupel": None, "absender": x["absender"],
                   "wahrheit": {"merkmale": {"familie": "anderes"}, "abgleich": None}}
        prompt = (f"Absender: {x['absender']['name']} <{x['absender']['email']}>\nVorgabe: {x['vorgabe']}\n"
                  f"Sprache: Deutsch\n3–6 Sätze plus Gruß mit Namen. Gib Betreff und Text aus.")
        jobs.append(one(x["id"], prompt, payload))
    await asyncio.gather(*jobs)


# Handoff cases: a tuple from the plan with exactly one switch changed
HANDOFF_VARIANTS = [{"absender": "unbekannt"}, {"absender": "unbekannt"}, {"ton": "kuendigungsandrohung"}, {"ton": "kuendigungsandrohung"}]


# Targeted addition: the pairwise plan does not cover the path "new problem, all details, not critical → normal to tech team"
EXTRA_TUPLES = [{"absender": "Admin", "tarif": "Business", "bekanntheit": "neu", "umfang_schwere": "ein/eingeschraenkt",
                 "angaben": "vollstaendig", "ton": "sachlich", "sprache": "de"}]


def plan_cases(seed=33):
    chosen = pairwise()
    rng = random.Random(seed)
    core = list(chosen)
    for variant in HANDOFF_VARIANTS:
        chosen.append({**rng.choice(core), **variant})
    chosen += EXTRA_TUPLES
    plan = []
    for i, t in enumerate(chosen):
        spec = build_spec(t, i) or build_spec(t, i + 1)
        plan.append(spec)
    (ROOT / "cases" / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(plan)} tuples (pairwise coverage)\n")
    head = ["#", "sender", "plan", "known as", "scope/severity", "details", "tone", "lang", "customer", "problem", "exp. match"]
    print(" | ".join(head))
    for i, s in enumerate(plan, 1):
        t = s["tupel"]
        print(" | ".join([f"m{i:02d}", t["absender"], t["tarif"], t["bekanntheit"], t["umfang_schwere"],
                          t["angaben"] + (f" {s['angaben']}" if t["angaben"] == "teilweise" else ""), t["ton"], t["sprache"],
                          s["kunde"], s["problem"]["beschreibung"][:45], str(s["wahrheit"]["abgleich"])]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["plan", "mails"])
    ap.add_argument("--model", default="claude-opus")
    a = ap.parse_args()
    if a.cmd == "plan":
        plan_cases()
    else:
        asyncio.run(generate_mails(a.model))
