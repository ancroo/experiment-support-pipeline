"""Reply from text blocks (S7). Slots come only from data, never from the LLM."""

from .data import find

PRIO = {"de": {"kritisch": "kritisch", "hoch": "hoch", "normal": "normal"},
        "en": {"kritisch": "critical", "hoch": "high", "normal": "normal"}}
MISSING = {
    "de": {"version": "die Versionsnummer von Aktenwerk", "fehlermeldung": "den genauen Wortlaut der Fehlermeldung (gern als Screenshot)",
           "seit_wann": "seit wann das Problem auftritt", "umfang": "ob nur ein Arbeitsplatz oder mehrere betroffen sind"},
    "en": {"version": "the Aktenwerk version number", "fehlermeldung": "the exact wording of the error message (a screenshot is welcome)",
           "seit_wann": "since when the problem has been occurring", "umfang": "whether only one workstation or several are affected"},
}


def blocks(decision, customer, lang):
    """The blocks after the free sentence, as a list of paragraphs."""
    out = []
    item_id = (decision["match"] or "").partition(":")[2]
    if decision["baustein"].startswith("B1"):
        i = find("stoerung", item_id)
        text = {"de": f"Das Problem ist uns bekannt: {i['title']} (seit {i['since'][11:16]} Uhr). {i['status_kunde']['de']} "
                      f"{i['workaround']['de']} Die nächste Aktualisierung ist für {i['next_update'][11:16]} Uhr angekündigt.",
                "en": f"We are aware of this problem: {i['title']} (since {i['since'][11:16]}). {i['status_kunde']['en']} "
                      f"{i['workaround']['en']} The next update is scheduled for {i['next_update'][11:16]}."}
        out.append(text[lang])
    elif decision["baustein"].startswith("B2"):
        t = find("ticket", item_id)
        out.append({"de": f"Das Problem ist uns aus Ihrem Vorgang {t['ticket_id']} bekannt. {t['stand_kunde']['de']}",
                    "en": f"We know this problem from your case {t['ticket_id']}. {t['stand_kunde']['en']}"}[lang])
    elif decision["baustein"].startswith("B3"):
        a = find("kb", item_id)
        out.append({"de": "Dafür gibt es eine Lösung:", "en": "There is a solution for this:"}[lang] + "\n" + a["loesung"][lang])
    elif decision["baustein"].startswith("B4"):
        items = "\n".join(f"- {MISSING[lang][m]}" for m in decision["rueckfrage"])
        out.append({"de": "Damit wir das Problem bearbeiten können, benötigen wir noch:",
                    "en": "So that we can work on the problem, we still need:"}[lang] + "\n" + items)
    if "technik" in decision["eskalation"]:
        p = PRIO[lang][decision["prioritaet"]]
        out.append({"de": f"Wir haben Ihr Anliegen mit Priorität {p} an unsere Technik übergeben.",
                    "en": f"We have passed your request on to our technical team with {p} priority."}[lang])
    if "vertrieb" in decision["eskalation"]:
        out.append({"de": f"Ihr Account-Manager {customer['account_manager']} meldet sich bei Ihnen.",
                    "en": f"Your account manager {customer['account_manager']} will get in touch with you."}[lang])
    return out


def compose(sentence, block_texts, contact, lang):
    greeting = {"de": f"Guten Tag {contact['name']},", "en": f"Dear {contact['name']},"}[lang]
    closing = {"de": "Ihr Aktenwerk-Support", "en": "Your Aktenwerk Support"}[lang]
    return "\n\n".join([greeting, sentence, *block_texts, closing])
