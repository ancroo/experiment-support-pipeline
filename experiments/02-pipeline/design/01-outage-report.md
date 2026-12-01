# Design: case family "outage report" (Störungsmeldung)

Status: **implemented** as pipeline v0 (first run 2026-10-26). Decisions are marked **[E1]** … (section 9); all were
implemented as proposed except E6 (size of the test set, see section 7).

The basis is the handbook from series 1 (R3 priority, R6 escalation, R7 replies, R8 missing details). The same
functional specification is to apply. Where the design interprets or extends the handbook, it says so.

Field names, values and text blocks are German: they are what the model sees and what ends up in the reply.

## 1. Scope

The family covers a mail whose **main concern is a technical problem with Aktenwerk**: error, crash, outage, login
technically broken, severely slowed down. Everything else (invoice, contract, data protection, spam, how-to questions
…) leaves the pipeline towards a human for now. In the test set 1–2 out-of-scope mails check exactly this exit.

## 2. Flow

| Step | Who | Input | Output | Size |
|---|---|---|---|---|
| S1 customer | code | sender | role, plan, product, account manager or "unknown" | – |
| S2 extraction | **LLM** | mail + field descriptions (section 3) | JSON with features | ~1.5 k tokens |
| S3 candidates | code | product, customer, mail subject + symptom | active incidents of the product, open tickets of the customer, top 3 KB articles | – |
| S4 matching | **LLM** | symptom + candidates (section 4) | per source: hit ID, `keine` (none) or `unklar` (unclear) | ~1.5 k tokens |
| S5 rules | code | features + match + customer data | category, priority, escalations, follow-up question, handoff to human | – |
| S6 free sentence | **LLM** | mail + chosen blocks | 1–2 sentences of reference/empathy | ~1 k tokens |
| S7 reply | code | blocks + slots + free sentence | finished reply mail | – |

Three small LLM calls instead of an agent loop with 27–60 k tokens. S4 is skipped if S3 returns no candidates.

## 3. Extraction schema (S2)

Every field has fixed values. `unklar` is allowed and explicitly wanted if the mail does not say.

| Field | Values | Definition |
|---|---|---|
| `familie` (family) | `stoerung` · `anderes` · `unklar` | Is the main concern a technical problem with Aktenwerk? |
| `weitere_anliegen` (further requests) | `nein` · `ja` | Does the mail also contain a request that is not an outage? |
| `umfang` (scope) | `ein_arbeitsplatz` · `mehrere` · `unklar` | How many workstations/people are affected according to the mail? ("me and my colleague" = several) |
| `schwere` (severity) | `blockiert` · `eingeschraenkt` · `unklar` | blocked = working with Aktenwerk impossible (does not start, no login, crash on every use); limited = slow, single function broken |
| `angabe_version` | `genannt` · `fehlt` | version number in the mail (given · missing) |
| `angabe_fehlermeldung` | `genannt` · `fehlt` | wording of the message or error code |
| `angabe_seit_wann` | `genannt` · `fehlt` | time or period of occurrence |
| `verweis_frueher` (earlier) | `ja` · `nein` | Does the customer say the problem occurred before? |
| `drohung` (threat) | `keine` · `kuendigung` · `rechtlich` | cancellation threatened, or lawyer/lawsuit/warning letter |
| `ton` (tone) | `sachlich` · `veraergert` | only for the free sentence, no influence on rules |
| `sprache` (language) | `de` · `en` · `andere` | |
| `symptom` | free text, 1 sentence | problem in its own words, only with details from the mail (for matching and escalation) |

The fourth detail from R8 ("one or several workstations") is `umfang`: `unklar` counts as a missing detail.

## 4. Matching (S4)

Code fetches the candidates, the LLM only decides the match:

| Source | Candidates (code) | Question to the LLM |
|---|---|---|
| Active incident | `system_status.active` for the customer's product | Does the mail describe this problem? → ID · `keine` · `unklar` |
| Open ticket | open tickets of the customer | Is it the same problem as in this ticket? → ID · `keine` · `unklar` |
| KB solution | top 3 from `search_kb(subject + symptom)` | Does an article describe a solution for exactly this problem? → ID · `keine` · `unklar` |

## 5. Rules (S5, code)

Terms: `bekannt` (known) = hit for an active incident **or** an open ticket. `kb` = KB hit.
`fehlend` (missing) = list of R8 details with `fehlt` or `umfang = unklar`.

### 5.1 Handoff to a human (checked first)

| # | Condition | Proposal |
|---|---|---|
| H1 | `familie` ≠ `stoerung` | human |
| H2 | `weitere_anliegen` = `ja` | human (until more families exist) |
| H3 | sender unknown | human **[E1]** |
| H4 | `sprache` = `andere` | human |
| H5 | `drohung` = `rechtlich` | human + escalation `recht` (legal) |
| H6 | `drohung` = `kuendigung` | human + escalation `vertrieb` (sales) **[E2]** |
| H7 | a match = `unklar` | human |
| H8 | `schwere` = `unklar` and `umfang` = `mehrere` | human (could be a critical outage) **[E4]** |

### 5.2 Decisions (if no handoff)

| Decision | Rule | Source |
|---|---|---|
| Category | `technische_stoerung` | R2 |
| Priority `kritisch` (critical) | `schwere` = blockiert ∧ `umfang` = mehrere ∧ ¬`bekannt` | R3.1 (known ticket counts as "already being handled" – interpretation) |
| Priority `hoch` (high) | otherwise, if `drohung` ≠ keine ∨ plan = Premium | R3.2 |
| Priority `normal` | otherwise | R3.4 |
| Escalation `technik` (tech) | ¬`bekannt` ∧ ¬`kb` ∧ (critical ∨ `fehlend` empty) | R6, R8 |
| Follow-up question | ¬`bekannt` ∧ ¬`kb` ∧ ¬critical ∧ `fehlend` not empty → **exactly** the missing details | R8 |
| Escalation `vertrieb` (sales) | `drohung` = kuendigung | R6 |
| Known ticket | no new escalation to `technik` **[E5]** | R6 (interpretation) |

`schwere = unklar` with one workstation is treated like `eingeschraenkt` (never critical).

## 6. Reply (S6 + S7)

Order: greeting → **free sentence** → exactly one of B1/B2/B3/B4 or B5 → B6 if applicable → closing.
All blocks exist in German and English. Slots come only from code/data.

| Block | When | Text (German, slots in {}) |
|---|---|---|
| A greeting | always | "Guten Tag {Name}," |
| F free sentence | always | from the LLM: 1–2 sentences referring to the concrete problem, empathy if `veraergert`. No promises, no facts except from the mail |
| B1 known incident | hit active incident | "Das Problem ist uns bekannt: {titel} (seit {seit}). {status_kunde} {workaround} Die nächste Aktualisierung ist für {next_update} angekündigt." |
| B2 known ticket | hit open ticket | "Das Problem ist uns aus Ihrem Vorgang {ticket_id} bekannt. {stand_kunde}" |
| B3 KB solution | KB hit | "Dafür gibt es eine Lösung:" + solution steps from the article, verbatim |
| B4 follow-up question | follow-up question | "Damit wir das Problem bearbeiten können, benötigen wir noch: {liste}" |
| B5 tech | escalation tech | "Wir haben Ihr Anliegen mit Priorität {prio} an unsere Technik übergeben." |
| B6 sales | escalation sales | "Ihr Account-Manager {name} meldet sich bei Ihnen." (R7) |
| Z closing | always | "Ihr Aktenwerk-Support" |

The English versions are in `pipeline/compose.py`. For this, the data in series 2 gets customer-facing fields:
tickets a field `stand_kunde`, incidents `status_kunde`, KB articles a separate section "Lösung" (solution). The free
sentence is **graded separately**.

## 7. Test plan

Mails are built from a combination of values. That way the **correct extraction values are known by construction**,
and the expected decisions follow from section 5.

| Dimension | Values |
|---|---|
| D1 sender | admin · user · unknown |
| D2 plan | Basic · Business · Premium (dropped for "unknown") |
| D3 known as | active incident · open ticket · KB solution · new |
| D4 scope × severity | one/limited · one/blocked · several/blocked |
| D5 details (R8) | complete · partial · none |
| D6 tone/threat | factual · angry · cancellation threat |
| D7 language | de · en |

Pairwise plan: every combination of two values occurs at least once. **12 mails** are enough for that (lower bound
4 × 3). Plus 1–2 out-of-scope mails for H1 **[E6]**. An LLM writes the mails from the specified values. Each mail is
checked against its spec, plus manual spot checks.

As built: 20 mails (the pairwise plan plus targeted handoff variants and one added tuple, see `cases/plan.json`) and
2 out-of-scope mails; Haiku and Opus with 3 repeats each, about 8–9 k tokens per mail. Series 3 grades the whole
decision and reply, not only S2/S4.

## 8. Metrics

| Metric | Meaning |
|---|---|
| Accuracy per field (S2, S4) | Where exactly is the model wrong? With confusion matrix, e.g. `blockiert` ↔ `eingeschraenkt` |
| Stability per field | same value in all repeats? |
| `unklar` rate | how often the model dodges. A wrong `unklar` is harmless but costs coverage |
| Coverage | share of mails without handoff to a human |
| **Precision of the automatically handled** | share of correctly decided mails among those not handed over. **The key number.** |
| Grounding of the free sentence | judge, only for that one sentence |
| Tokens per mail | cost |

Errors are separated by consequence: **dangerous** (gefährlich: a wrong decision reaches the customer) vs.
**costly** (teuer: needless handoff to a human).

## 9. Open decisions

| # | Question | Decision |
|---|---|---|
| E1 | Unknown sender reports an outage (e.g. new employee, not registered yet) | human |
| E2 | Cancellation threat: automatic (blocks + `vertrieb`) or human? | human. Customer retention matters more than automation here |
| E3 | Confirm a critical outage automatically and pass it to tech? | automatic, because time-critical. Tech is a human anyway |
| E4 | `schwere` unclear with several affected | human |
| E5 | Known open ticket: escalate to tech again? | no, only report the status |
| E6 | 12 mails + 2 out-of-scope, or fully pairwise with 16? | proposed 12 + 2; built 20 + 2 (section 7) |
