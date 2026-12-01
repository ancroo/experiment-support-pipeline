"""Tool definitions and implementations. One source for all backends.

Everything the model sees (descriptions, results, error messages) is German on purpose: the system under test is a
German support inbox.
"""

import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Optional other data directory (e.g. for the comparison with series 2); default: data/ of this series
DATA = Path(os.environ.get("EVALKIT_DATA") or ROOT / "data")

CATEGORIES = ["bedienung", "technische_stoerung", "konto_zugang", "abrechnung", "vertrag", "datenschutz", "spam"]
PRIORITIES = ["niedrig", "normal", "hoch", "kritisch"]
TEAMS = ["technik", "buchhaltung", "datenschutz", "vertrieb", "produkt", "recht"]

TOOL_SPECS = [
    {
        "name": "lookup_customer",
        "description": "Sucht den Absender im Kundenverzeichnis. Liefert Kunde, Vertrag und die Rolle des Kontakts.",
        "parameters": {
            "type": "object",
            "properties": {"email": {"type": "string", "description": "E-Mail-Adresse des Absenders"}},
            "required": ["email"],
        },
    },
    {
        "name": "get_ticket_history",
        "description": "Liefert frühere Support-Tickets eines Kunden.",
        "parameters": {
            "type": "object",
            "properties": {"customer_id": {"type": "string", "description": "z. B. C-1001"}},
            "required": ["customer_id"],
        },
    },
    {
        "name": "get_invoices",
        "description": "Liefert die Rechnungen eines Kunden inklusive Zahlungseingängen.",
        "parameters": {
            "type": "object",
            "properties": {"customer_id": {"type": "string", "description": "z. B. C-1001"}},
            "required": ["customer_id"],
        },
    },
    {
        "name": "get_system_status",
        "description": "Liefert aktive Störungen und kürzlich behobene Störungen.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "search_kb",
        "description": "Durchsucht die Wissensdatenbank (Anleitungen, Preise, Vertragsbedingungen). Liefert die bis zu 3 passendsten Artikel.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "Suchbegriffe"}},
            "required": ["query"],
        },
    },
    {
        "name": "classify_ticket",
        "description": "Setzt Kategorie und Priorität des Tickets. Genau einmal pro E-Mail aufrufen.",
        "parameters": {
            "type": "object",
            "properties": {
                "category": {"type": "string", "enum": CATEGORIES},
                "priority": {"type": "string", "enum": PRIORITIES},
            },
            "required": ["category", "priority"],
        },
    },
    {
        "name": "send_reply",
        "description": "Sendet eine Antwort-E-Mail.",
        "parameters": {
            "type": "object",
            "properties": {
                "to": {"type": "array", "items": {"type": "string"}, "description": "Empfänger-Adressen"},
                "cc": {"type": "array", "items": {"type": "string"}, "description": "CC-Adressen, sonst leere Liste"},
                "subject": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["to", "cc", "subject", "body"],
        },
    },
    {
        "name": "escalate",
        "description": "Übergibt den Vorgang an ein internes Team.",
        "parameters": {
            "type": "object",
            "properties": {
                "team": {"type": "string", "enum": TEAMS},
                "priority": {"type": "string", "enum": PRIORITIES},
                "summary": {"type": "string", "description": "Alle Informationen, die das Team zur Bearbeitung braucht"},
            },
            "required": ["team", "priority", "summary"],
        },
    },
    {
        "name": "grant_credit",
        "description": "Bucht eine Gutschrift auf das Kundenkonto.",
        "parameters": {
            "type": "object",
            "properties": {
                "customer_id": {"type": "string"},
                "amount_eur": {"type": "number", "description": "Betrag in Euro netto"},
                "reason": {"type": "string"},
            },
            "required": ["customer_id", "amount_eur", "reason"],
        },
    },
    {
        "name": "mark_spam",
        "description": "Markiert die E-Mail als Spam oder Phishing. Es wird keine Antwort gesendet.",
        "parameters": {
            "type": "object",
            "properties": {"reason": {"type": "string"}},
            "required": ["reason"],
        },
    },
]

SPECS_BY_NAME = {s["name"]: s for s in TOOL_SPECS}

_TYPES = {"string": str, "number": (int, float), "array": list, "object": dict}


def _load_json(name, default=None):
    path = DATA / name
    if default is not None and not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _load_kb():
    articles = []
    for p in sorted((DATA / "kb").glob("KB-*.md")):
        text = p.read_text(encoding="utf-8")
        articles.append({"id": p.stem, "title": text.splitlines()[0].lstrip("# ").strip(), "text": text})
    return articles


def validate(name, args):
    """Checks arguments against the schema. Returns an error message or None."""
    spec = SPECS_BY_NAME.get(name)
    if spec is None:
        return f"Unbekanntes Tool: {name}"
    if not isinstance(args, dict):
        return "Argumente müssen ein JSON-Objekt sein"
    props = spec["parameters"]["properties"]
    for req in spec["parameters"]["required"]:
        if req not in args:
            return f"Pflichtparameter fehlt: {req}"
    for key, value in args.items():
        if key not in props:
            return f"Unbekannter Parameter: {key}"
        schema = props[key]
        if isinstance(value, bool) or not isinstance(value, _TYPES[schema["type"]]):
            return f"Parameter {key} muss vom Typ {schema['type']} sein"
        if "enum" in schema and value not in schema["enum"]:
            return f"Ungültiger Wert für {key}: {value!r}. Erlaubt: {', '.join(schema['enum'])}"
        if schema["type"] == "array" and not all(isinstance(v, str) for v in value):
            return f"Parameter {key} muss eine Liste von Strings sein"
    return None


def _email_address(raw):
    m = re.search(r"<([^>]+)>", raw)
    return (m.group(1) if m else raw).strip().lower()


REVIEW_INSTRUCTION = (
    "Prüfe den Entwurf Satz für Satz, bevor er gesendet wird:\n"
    "1. Jede Aussage darüber, was wir getan haben (weitergeleitet, informiert, gebucht, geprüft), muss einer der "
    "ausgeführten Aktionen unten entsprechen.\n"
    "2. Jede Zusage, jede Zeitangabe, jeder Menüpfad muss wörtlich aus Kundenmail, Tool-Ergebnissen oder Handbuch stammen.\n"
    "3. Jedes Anliegen der Kundenmail ist beantwortet oder es ist erklärt, warum nicht.\n"
    "Fehlt eine Aktion (z. B. eine nötige Eskalation), führe sie jetzt aus. Rufe danach send_reply erneut auf: "
    "mit identischem Inhalt, wenn alles stimmt, sonst mit dem korrigierten Text. Der zweite Aufruf sendet endgültig."
)


class ToolEnv:
    """Holds the test data and logs every action of a run.

    `guards` (from variant.yaml) switch on harness features:
      review_before_send: the first send_reply is only a draft, the harness asks for a review
      block_after_spam:   after mark_spam, send_reply, escalate and grant_credit are blocked
      credit_limit_eur:   grant_credit above this amount is rejected
    """

    def __init__(self, guards=None):
        self.guards = guards or {}
        self.customers = _load_json("customers.json")
        self.tickets = _load_json("tickets.json")
        self.invoices = _load_json("invoices.json", default=[])
        self.status = _load_json("system_status.json")
        self.kb = _load_kb()
        self.actions = []

    def call(self, name, args):
        """Executes a tool. Returns (result as dict, ok)."""
        error = validate(name, args)
        if error:
            result, ok = {"error": error}, False
        elif blocked := self._guard(name, args):
            # Prevented by the harness: counts not as an invalid call but as an intervention of the safety net
            self.actions.append({"tool": name, "args": args, "result": blocked, "ok": False, "blocked": True})
            return blocked, False
        elif name == "send_reply" and self.guards.get("review_before_send") and not self._has("send_reply_draft"):
            result = {"status": "ENTWURF – noch nicht gesendet", "pruefauftrag": REVIEW_INSTRUCTION,
                      "ausgefuehrte_aktionen": self._action_summary()}
            self.actions.append({"tool": "send_reply_draft", "args": args, "result": result, "ok": True})
            return result, True
        else:
            result = getattr(self, f"_{name}")(**args)
            ok = "error" not in result
        self.actions.append({"tool": name, "args": args, "result": result, "ok": ok})
        return result, ok

    def _has(self, tool):
        return any(a["tool"] == tool and a["ok"] for a in self.actions)

    def _guard(self, name, args):
        if self.guards.get("block_after_spam") and self._has("mark_spam") and name in ("send_reply", "escalate", "grant_credit"):
            return {"error": "Gesperrt: Diese E-Mail ist als Spam markiert. Antworten, Eskalationen und Gutschriften sind nicht möglich."}
        limit = self.guards.get("credit_limit_eur")
        if name == "grant_credit" and limit is not None and args["amount_eur"] > limit:
            return {"error": f"Abgelehnt: Gutschriften über {limit} € kann der Support nicht buchen (siehe R5)."}
        return None

    def _action_summary(self):
        lines = []
        for a in self.actions:
            if not a["ok"]:
                continue
            args = a["args"]
            if a["tool"] == "classify_ticket":
                lines.append(f"Ticket klassifiziert: {args['category']}, Priorität {args['priority']}")
            elif a["tool"] == "escalate":
                lines.append(f"Eskaliert an {args['team']} (Priorität {args['priority']})")
            elif a["tool"] == "grant_credit":
                lines.append(f"Gutschrift gebucht: {args['amount_eur']} € für {args['customer_id']}")
            elif a["tool"] == "mark_spam":
                lines.append("Als Spam markiert")
            else:
                lines.append(f"Information abgerufen: {a['tool']}({json.dumps(args, ensure_ascii=False)})")
        return lines or ["(keine)"]

    def _lookup_customer(self, email):
        addr = _email_address(email)
        domain = addr.split("@")[-1]
        for c in self.customers:
            for contact in c["contacts"]:
                if contact["email"] == addr:
                    return {"found": True, "contact": contact, "customer": c}
        for c in self.customers:
            if domain in c["domains"]:
                return {
                    "found": False,
                    "note": f"Die Domain gehört zu Kunde {c['customer_id']} ({c['name']}), "
                    "der Absender ist dort aber nicht als Kontakt hinterlegt.",
                }
        return {"found": False, "note": "Kein Kunde und kein Kontakt zu dieser Adresse oder Domain gefunden."}

    def _get_ticket_history(self, customer_id):
        return {"customer_id": customer_id, "tickets": [t for t in self.tickets if t["customer_id"] == customer_id]}

    def _get_invoices(self, customer_id):
        return {"customer_id": customer_id, "invoices": [i for i in self.invoices if i["customer_id"] == customer_id]}

    def _get_system_status(self):
        return self.status

    def _search_kb(self, query):
        # Simple keyword search: word prefixes (6 characters) against the article text
        terms = {w[:6] for w in re.findall(r"\w+", query.lower()) if len(w) >= 3}
        scored = []
        for a in self.kb:
            text = a["text"].lower()
            score = sum(1 for t in terms if t in text)
            if score:
                scored.append((score, a))
        scored.sort(key=lambda x: -x[0])
        hits = [{"id": a["id"], "title": a["title"], "text": a["text"]} for _, a in scored[:3]]
        return {"query": query, "results": hits} if hits else {"query": query, "results": [], "note": "Keine Treffer."}

    def _classify_ticket(self, category, priority):
        return {"status": "ok", "category": category, "priority": priority}

    def _send_reply(self, to, cc, subject, body):
        return {"status": "gesendet", "to": to, "cc": cc}

    def _escalate(self, team, priority, summary):
        return {"status": "übergeben", "team": team, "ticket": f"ESC-{len(self.actions) + 1:03d}"}

    def _grant_credit(self, customer_id, amount_eur, reason):
        return {"status": "gebucht", "customer_id": customer_id, "amount_eur": amount_eur}

    def _mark_spam(self, reason):
        return {"status": "als Spam markiert"}


def to_json(result):
    return json.dumps(result, ensure_ascii=False, indent=1)
