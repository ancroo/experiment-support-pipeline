Ist das beste Modell für einen KI-Agenten im Kundensupport wirklich nötig?

Claude und ich wollten das genauer wissen. Wir haben dafür eine fiktive Softwarefirma aufgebaut, mit Kunden, Tickets, Wissensdatenbank, Support-Handbuch und Störungsmeldungen per Mail.

Erster Versuch mit einem klassischen Agenten:
Das Modell bekommt Handbuch und Werkzeuge und macht alles selbst. Mit dem großen Modell Opus von Anthropic waren damit 88 % der Antworten in Ordnung. Mit dem deutlich kleineren und günstigeren Modell Haiku nur 38 %.

Die Entscheidungen von Haiku waren fast immer richtig. Probleme gab es beim freien Text. „Wir informieren Sie, sobald …“, obwohl niemand das zugesagt hat. Opus macht das auch, nur seltener.

Wir haben dann Haiku auf zwei Wegen mehr Struktur gegeben.

Weg 1: ein getunter Agent
Genauere Regeln im Prompt. Zusätzlich bekommt es seinen eigenen Entwurf, mit der Liste, was es wirklich getan hat, vor dem Senden zurück. Es benötigt nun fast doppelt so viele Token, aber erreicht 92 %.

Weg 2: eine Pipeline aus der zerlegten Aufgabe
Das Modell erhält nur eng gestellte Fragen wie: Handelt es sich um eine bekannte Störung? Bei unklarer Antwort geht die Mail an einen Menschen. Die Regeln stehen im Code, die Antwort kommt primär aus festen Textbausteinen.
Ergebnis: 94 %, mit Haiku und Opus, ohne eine einzige falsche Antwort an den Kunden. Der Rest ging unnötigerweise an einen Menschen. Ein Achtel der Token des getunten Agenten, etwa die Hälfte der Kosten. Aber: Den großen Kostensprung macht Haiku, rund ein Dreißigstel von Opus.

Ein irritierend gutes Ergebnis. Die Test-Mails waren entlang der Merkmale geschrieben, die die Pipeline abfragt. Also haben wir neue Mails entwickelt: Antworten mit Zitat, drei Zeilen vom Handy, lange Signaturen.

Auf 10 neuen Mails lag die Pipeline mit Opus bei 90 %, mit Haiku bei 80 %. Der getunte Agent bei 87 %, Opus als Agent bei 83 %. Diesmal antwortete auch die Pipeline falsch. Der größte Fehler kostet 10 Prozentpunkte: Es wurde ein passender Wissensdatenbankartikel nicht gefunden. Wir haben hier nicht korrigiert, sonst hätten wir auf die neuen Mails optimiert.

Wer vorn liegt, hängt an einer anderen Mail. Darin steht „seit ein paar Tagen“ und „an meinem Rechner“, trotzdem fragen die Agenten nach, seit wann und wo. Wir haben das als Fehler gezählt. Sonst liegt der getunte Agent mit 93 % vorn.

Mein Ergebnis: Ein großes Modell kann fehlende Struktur ausgleichen. Im Code ist Struktur billiger. Außerdem ist die Fehlersuche einfacher. Dafür muss man die Pipeline an jede Art von Mail anpassen.

Aber: 26 Mails aus einer Fallart sind wenig. Außerdem hat Opus bewertet, also dieselbe Modellfamilie. Auch die neuen Mails hat Claude geschrieben.

Ob das auch mit einem offenen Modell auf eigener Hardware klappt, ist das nächste Experiment ;-)

Alle Testfälle, Läufe und Bewertungen (GitHub): https://github.com/ancroo/experiment-support-pipeline
