# Series 2: pipeline

The task is decomposed: the LLM answers small, narrowly posed questions (features of the mail, match with known
incidents/tickets/KB), rules run in code, and the reply is built from text blocks plus one free sentence. `unklar`
(unclear) leads to a handoff to a human.

Procedure per case family: design (design/) → agreement → test mails by dimensions → measurement.

| Case family | Design | Status |
|---|---|---|
| Outage report | [design/01-outage-report.md](design/01-outage-report.md) | v0 built, first run Haiku/Opus: [reports/v0_haiku_opus.html](reports/v0_haiku_opus.html) |

Prompts, field names and values (`familie`, `schwere`, `unklar`, …), text blocks and test mails are German: the
pipeline processes a German support inbox, and the values are stored in the runs.

## Test mails

`cases/mails/m01`–`m20` are generated from a pairwise plan over seven dimensions (sender, plan, known as, scope ×
severity, details given, tone, language), plus targeted handoff variants (unknown sender, cancellation threat) and one
added tuple, see `pipeline/casegen.py`, `cases/plan.json` and section 7 of the design. Each mail stores its
tuple and the true features, so the expected decisions follow by construction; the report lists the tuple for every
mail. `x01_rechnung` (question about an invoice) and `x02_bedienfrage` (how-to question) are out of scope and must go
to a human.

| Mail | Sender | Known as | Scope / severity | Lang. | What it is |
|---|---|---|---|---|---|
| m01 | user | KB solution (KB-111) | one / blocked | en | Aktenwerk no longer starts on one PC after a Windows update |
| m02 | admin | open ticket (T-4652) | several / limited | de | Angry: ZIP export of large files aborts |
| m03 | admin | new | several / blocked | en | Crash right after login, all details given |
| m04 | user | new | one / limited | de | Angry: waiting-room call display shows no patients |
| m05 | user | active incident (INC-77) | several / limited | en | Full-text search very slow |
| m06 | admin | KB solution (KB-111) | one / blocked | de | Angry: no start after Windows update (as m01) |
| m07 | user | active incident (INC-78) | several / blocked | de | Angry: login to the practice cloud fails |
| m08 | user | open ticket (T-4587) | one / limited | en | beA sending aborts with error 0x3E |
| m09 | admin | KB solution (KB-104) | one / limited | de | beA sending fails, certificate expired |
| m10 | admin | open ticket (T-4655) | one / blocked | en | Angry: crash when opening files |
| m11 | user | open ticket (T-4675) | several / blocked | de | Program freezes at start |
| m12 | admin | active incident (INC-77) | several / limited | en | Full-text search very slow (as m05, Premium) |
| m13 | user | new | one / blocked | de | Crash right after login, no details |
| m14 | user | active incident (INC-78) | several / blocked | de | Login to the practice cloud fails, no details |
| m15 | user | new | several / limited | en | Angry: deadline calendar shows every deadline twice |
| m16 | unknown | open ticket (T-4655) | one / blocked | en | Handoff: unknown sender reports a crash |
| m17 | unknown | new | several / blocked | en | Handoff: unknown sender, crash after login |
| m18 | user | open ticket (T-4675) | several / blocked | de | Handoff: freeze at start plus cancellation threat |
| m19 | user | new | one / limited | de | Handoff: duplicate deadlines plus cancellation threat |
| m20 | admin | new | one / limited | de | Waiting-room display shows no patients, all details given |
| x01_rechnung | – | – | – | de | Out of scope: question about an invoice |
| x02_bedienfrage | – | – | – | de | Out of scope: how-to question |

## Holdout mails

`cases/holdout/h01`–`h13` were added on 2026-11-29, after pipeline v0 was built and measured, to test it on mails it
was not designed from. They were written one by one by Claude Opus 5.5 in a chat session, **not** generated from the
pairwise plan and not along the extraction dimensions, and deliberately include what real inboxes contain: replies with
quoted text, a forwarded mail (h12, a handoff case), a three-line phone mail, signatures and disclaimers, other wording for known incidents, a KB
article for the wrong product as a trap. Pipeline code, prompts, rules and data are unchanged (v0). The true features
and the match are set by hand; the expected decisions follow from the rules as for the main set.

| Mail | Sender | Known as | Scope / severity | Lang. | What it is |
|---|---|---|---|---|---|
| h01 | user, Premium | active incident (INC-77) | several / limited | de | "The search just keeps spinning", no error text |
| h02 | user | active incident (INC-78) | several / blocked | de | Three lines from a phone, lower case: cloud login fails |
| h03 | user | open ticket (T-4661) | one / limited | de | Annoyed: card terminal not recognised again |
| h04 | admin, Premium | open ticket (T-4670) | several / limited | en | IT admin adds technical details to the open crash case |
| h05 | admin | KB solution (KB-109) | several / limited | de | Prescriptions no longer print after update 8.2, long disclaimer |
| h06 | admin | KB solution (KB-110) | one / blocked | de | "License server not reachable" on one workstation |
| h07 | admin | new | several / blocked | de | Urgent: Aktenwerk starts on none of six workstations → critical |
| h08 | admin | new | one / limited | de | Letterhead missing in print-outs; KB-109 (printing, other product) is a trap |
| h09 | admin | open ticket (T-4652) | several / limited | de | Annoyed reply with quoted support mail: ZIP export still aborts |
| h10 | user, Premium | active incident (INC-78) | one / blocked | en | Cannot log in to the cloud from home office |
| h11 | admin | open ticket (T-4587) | several / limited | de | Handoff: beA error plus an invoice complaint |
| h12 | unknown | (T-4655) | several / limited | de | Handoff: external IT provider forwards a customer's mail |
| h13 | admin | new | one / limited | de | Handoff: data loss on saving plus threat of damages and a lawyer |

## Commands (from this folder)

```bash
uv run python -m pipeline.casegen plan                        # tuples from dimensions (pairwise) → cases/plan.json
uv run python -m pipeline.casegen mails --model claude-opus   # generate mails from the specs → cases/mails/
uv run python -m pipeline.run --model claude-haiku --repeats 3
uv run python -m pipeline.run --model claude-haiku --repeats 3 --set holdout   # cases/holdout → runs-holdout/
uv run python -m pipeline.report runs/<a> runs/<b> --out reports/<name>.html
```

**Handbook (2026-11-24):** for the comparison with series 1, `data/richtlinien.md` got three clarifications that match
the interpretations in section 5 of the design (see [../03-comparison/README.md](../03-comparison/README.md)). The
pipeline does not read the handbook.
