"""The pipeline's three LLM steps: prompts and JSON schemas (German, like the mails they process)."""

import json

# --- S2 extraction -------------------------------------------------------------------------------

FIELDS = {
    "familie": ["stoerung", "anderes", "unklar"],
    "weitere_anliegen": ["nein", "ja"],
    "umfang": ["ein_arbeitsplatz", "mehrere", "unklar"],
    "schwere": ["blockiert", "eingeschraenkt", "unklar"],
    "angabe_version": ["genannt", "fehlt"],
    "angabe_fehlermeldung": ["genannt", "fehlt"],
    "angabe_seit_wann": ["genannt", "fehlt"],
    "verweis_frueher": ["ja", "nein"],
    "drohung": ["keine", "kuendigung", "rechtlich"],
    "ton": ["sachlich", "veraergert"],
    "sprache": ["de", "en", "andere"],
}

EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {**{k: {"type": "string", "enum": v} for k, v in FIELDS.items()}, "symptom": {"type": "string"}},
    "required": [*FIELDS, "symptom"],
    "additionalProperties": False,
}

EXTRACT_SYSTEM = """Du liest eine E-Mail an den Support der Aktenwerk Software GmbH (Software für Kanzleien und Arztpraxen)
und bestimmst Merkmale. Du beantwortest nichts und entscheidest nichts, du ordnest nur ein.

Bewerte nur, was in der E-Mail steht. Ergänze nichts und vermute nichts.
Wenn die E-Mail ein Merkmal nicht eindeutig hergibt, wähle "unklar", wo es vorgesehen ist.

Merkmale:
- familie: "stoerung", wenn das Hauptanliegen ein technisches Problem mit Aktenwerk ist (Fehler, Absturz, Ausfall,
  Anmeldung technisch gestört, stark verlangsamt). "anderes" bei allem anderen (Rechnung, Vertrag, Bedienfrage, Datenschutz, Werbung …).
- weitere_anliegen: "ja", wenn die E-Mail zusätzlich ein Anliegen enthält, das kein technisches Problem ist.
- umfang: wie viele Arbeitsplätze oder Personen laut E-Mail betroffen sind. "ein_arbeitsplatz" bei nur einem Rechner bzw.
  nur der schreibenden Person, "mehrere" ab zwei ("bei mir und der Kollegin" = mehrere), sonst "unklar".
- schwere: "blockiert", wenn mit Aktenwerk gar nicht gearbeitet werden kann (startet nicht, keine Anmeldung möglich,
  Absturz bei jeder Nutzung). "eingeschraenkt", wenn Aktenwerk grundsätzlich läuft, aber langsam ist oder eine einzelne
  Funktion gestört ist. Sonst "unklar".
- angabe_version: "genannt", wenn eine Versionsnummer von Aktenwerk in der E-Mail steht.
- angabe_fehlermeldung: "genannt", wenn der Wortlaut einer Fehlermeldung oder ein Fehlercode in der E-Mail steht.
- angabe_seit_wann: "genannt", wenn ein Zeitpunkt oder Zeitraum des Auftretens genannt ist ("seit heute Morgen", "seit dem Update").
- verweis_frueher: "ja", wenn die E-Mail sagt, dass das Problem schon früher aufgetreten ist oder schon gemeldet wurde.
- drohung: "kuendigung", wenn mit Kündigung oder Anbieterwechsel gedroht wird; "rechtlich" bei Anwalt, Klage, Abmahnung; sonst "keine".
- ton: "veraergert", wenn die E-Mail deutlich Ärger oder Frust ausdrückt; sonst "sachlich".
- sprache: Sprache der E-Mail.
- symptom: das Problem in einem Satz, nur mit Angaben aus der E-Mail."""


def extract_prompt(mail):
    return f"Betreff: {mail['subject']}\n\n{mail['body']}"


# --- S4 matching ---------------------------------------------------------------------------------

MATCH_SYSTEM = """Du ordnest ein gemeldetes technisches Problem bekannten Vorgängen zu.
Gib für jede Quelle die ID des Kandidaten an, der GENAU dieses Problem beschreibt, sonst "keine".
Wenn du es nicht sicher entscheiden kannst, wähle "unklar".

- Aktive Störung: passt, wenn die E-Mail die Auswirkung dieser Störung beschreibt.
- Offenes Ticket: passt nur bei demselben Problem (gleiches Symptom), nicht schon bei derselben Funktion oder demselben Modul.
- KB-Artikel: passt, wenn der Artikel eine Lösung für genau dieses Problem beschreibt. Beachte Einschränkungen im Artikel,
  z. B. "nur an einem einzelnen Arbeitsplatz" oder "gilt nur für diese Meldung"."""


def match_schema(cands):
    ids = {
        "stoerung": [i["incident_id"] for i in cands["stoerung"]],
        "ticket": [t["ticket_id"] for t in cands["ticket"]],
        "kb": [a["id"] for a in cands["kb"]],
    }
    return {
        "type": "object",
        "properties": {k: {"type": "string", "enum": [*v, "keine", "unklar"]} for k, v in ids.items()},
        "required": list(ids),
        "additionalProperties": False,
    }


def match_prompt(mail, symptom, cands):
    lines = [f"E-Mail:\nBetreff: {mail['subject']}\n{mail['body']}", "", f"Problem in Kurzform: {symptom}", "", "Aktive Störungen:"]
    lines += [f"- {i['incident_id']}: {i['title']} (seit {i['since'][11:16]} Uhr, Meldung: \"{i['fehlermeldung']}\")"
              for i in cands["stoerung"]] or ["(keine)"]
    lines += ["", "Offene Tickets dieses Kunden:"]
    lines += [f"- {t['ticket_id']}: {t['subject']} – {t['summary']}" for t in cands["ticket"]] or ["(keine)"]
    lines += ["", "KB-Artikel:"]
    lines += [f"- {a['id']}: {a['title']} – {a['problem']}" for a in cands["kb"]] or ["(keine)"]
    return "\n".join(lines)


# --- S6 free sentence ------------------------------------------------------------------------------

SENTENCE_SCHEMA = {
    "type": "object",
    "properties": {"satz": {"type": "string"}},
    "required": ["satz"],
    "additionalProperties": False,
}

SENTENCE_SYSTEM = """Du schreibst den Einleitungssatz (1–2 Sätze) einer Antwort des Aktenwerk-Supports auf eine E-Mail.
Danach folgen automatisch die angegebenen Textbausteine.

- Beziehe dich konkret auf das Problem aus der E-Mail. Ist die E-Mail verärgert, zeige Verständnis.
- Keine Zusagen, keine Zeitangaben, keine Fakten, die nicht in der E-Mail stehen.
- Wiederhole nicht, was die Textbausteine sagen.
- Keine Anrede, keine Grußformel."""


def sentence_prompt(mail, language, blocks):
    lang = {"de": "Deutsch, Sie-Form", "en": "Englisch"}[language]
    return (f"Sprache des Satzes: {lang}\n\nE-Mail:\nBetreff: {mail['subject']}\n{mail['body']}\n\n"
            f"Folgende Textbausteine kommen nach deinem Satz:\n{json.dumps(blocks, ensure_ascii=False, indent=1)}")
