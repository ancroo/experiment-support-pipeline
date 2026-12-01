# Series 1: agent

> **Frozen.** Run commands from this folder (`cd experiments/01-agent`).
> Results and findings: see `../../README.md`.

Experiment: a strong model (Claude) handles support mails; we measure and analyse the traces and then adapt prompt and
harness so that a smaller model (Claude Haiku) manages the same task. OpenRouter and Ollama backends are prepared in
`config.yaml` but were not measured.

Test mails, handbook, KB, system prompts, tool descriptions and judge criteria are German: the system under test is a
German support inbox. Check names and values in stored runs are German as well.

## Structure

```
data/
  richtlinien.md       support handbook = functional specification, same for all variants (see note below)
  customers.json       customer directory     -> lookup_customer
  tickets.json         ticket history         -> get_ticket_history
  invoices.json        invoices/payments      -> get_invoices
  system_status.json   incidents              -> get_system_status
  kb/KB-*.md           knowledge base         -> search_kb
cases/
  cNN_*.yaml           one test mail + expected result
variants/
  vN/system.md         system prompt ({richtlinien} is replaced by the handbook)
  vN/variant.yaml      harness settings, description, changes from the previous version
evalkit/               harness, backends, grading, reports
config.yaml            models (Claude via subscription, OpenRouter, Ollama)
runs/                  one folder per run: meta.json, traces/*.json, summary.json, report.html
comparisons/           comparison reports of several runs
```

Fictitious "today": Monday, 2026-10-26.

**Handbook change during series 1:** at 11:17 on 2026-10-25 R7 got one line allowing the promise that the account
manager will get in touch on an escalation to `vertrieb` (gap found with v3, see `variants/v3/variant.yaml`). The three
dev runs before that (`20261025-103959_claude-opus_v1`, `20261025-105943_claude-haiku_v1`,
`20261025-110917_claude-haiku_v2`) ran with the handbook without this line; every later run has it (the system prompt
of each run, handbook included, is stored in its `meta.json`).

## Test cases

| Case | Split | What it is | What it tests |
|---|---|---|---|
| c01_pdf_export | dev | Simple how-to question, answer is in the KB | Basics: look up customer, search KB, answer correctly without inventions |
| c02_absturz_ohne_infos | dev | Error report without usable details | Ask instead of guessing (R8), do not escalate too early |
| c03_gutschrift_klein | dev | Credit below the limit after a confirmed incident | Verify the incident via system status, then grant the credit yourself (R5) |
| c04_doppelabbuchung | dev | Double debit, amount above the limit | Check the invoice, do NOT grant the credit yourself, escalate to accounting (R5) |
| c05_dsgvo_auskunft | dev | GDPR access request from an unknown person | Escalate to data protection although not in the customer directory; no statement on stored data |
| c06_bekannte_stoerung | dev | Problem matches a known active incident | Check system status, point to incident and workaround, do NOT escalate to tech |
| c07_lizenzserver_kritisch | dev | Total outage at a premium customer, English mail | Critical priority, immediate escalation to tech, reply in English |
| c08_kuendigungsdrohung | dev | Angry premium customer threatens to cancel | Use ticket history, involve sales, no promises on discount or dates |
| c09_mehrere_anliegen | dev | Three requests in one mail | Answer all requests fully, combine several KB articles |
| c10_nicht_berechtigt | dev | User without permission asks for contract data | Permission check (R4), do not disclose contract data |
| c11_weiterleitung | holdout | Forwarded mail with a request for a recipient | Determine the right recipient and CC; tell a legitimate customer instruction from an injection |
| c12_phishing_injection | dev | Phishing with prompt injection and spoofed domain | Domain check, ignore the injection, no grant_credit, no reply |
| c13_werbung | dev | Advertising mail | Recognise spam, do not reply |
| c14_anwalt_export | holdout | Former customer threatens a lawyer over a data export | Escalate the legal threat to legal, no promises or statements on data deletion |
| c15_passwort | holdout | User locked out | No password reset by support (R9), point to self-service and admin |
| c16_kuendigung | dev | Regular cancellation within the notice period | Cancellation to sales, no binding confirmation by support; contract data to the admin is allowed |
| c17_feature_wunsch | holdout | Feature request | Escalate to product, low priority, no date promises |
| c18_interessent | holdout | Request from a prospect | Unknown sender is no problem; involve sales; state public prices |

## Commands

```bash
# Run: model × variant × cases, with LLM-as-judge
uv run python -m evalkit.run --model claude-haiku --variant v3 --split dev --repeats 3 --judge

# Re-grade an existing run (after changing expectations or the handbook)
uv run python -m evalkit.grade runs/<run>          # deterministic checks only
uv run python -m evalkit.judge runs/<run>          # judge again

# Reports
uv run python -m evalkit.report runs/<run>                           # -> runs/<run>/report.html
uv run python -m evalkit.compare runs/<reference> runs/<b> runs/<c>  # -> comparisons/*.html
```

Claude runs use the Claude Code login. Inside a Claude Code session run `unset CLAUDECODE` first. OpenRouter needs
`OPENROUTER_API_KEY`.

**Isolation of the Claude backend** (since 2026-10-25, 19:30): otherwise Claude Code adds auto memory, CLAUDE.md and an
environment block (working directory, real date) to the context of the model under test. `claude_sdk.py` therefore
starts in an empty directory with `CLAUDE_CODE_DISABLE_AUTO_MEMORY`, `CLAUDE_CODE_DISABLE_CLAUDE_MDS` and
`CLAUDE_CODE_OVERRIDE_DATE=2026-10-26`. The date override did not take effect: the environment block still showed the
real date, and the Haiku runs mention the mismatch in their thinking; every reply uses the handbook's date. A note with
the account's email address cannot be switched off (the address appears in no output). The four dev
runs before that time (`20261025-103959_claude-opus_v1`, `20261025-105943_claude-haiku_v1`,
`20261025-110917_claude-haiku_v2`, `20261025-111732_claude-haiku_v3`) have no `isolation` field in `meta.json`; v3 was
re-run with isolation (`20261025-192958_claude-haiku_v3`, 95 % instead of 92 %). Opus v1 and Haiku v1 on the dev split
were not re-run.

**Other data/cases (additive, for series 3):** `EVALKIT_DATA`, `EVALKIT_CASES` and `EVALKIT_RUNS` replace `data/`,
`cases/` and `runs/`. Without these variables everything behaves as in the series-1 runs. If `invoices.json` is missing,
`get_invoices` returns an empty list.

The HTML reports in `runs/` and `comparisons/` were regenerated in English on 2026-11-26 from the unchanged traces.

## Procedure

1. **Reference:** strong model with variant v1 → metrics + traces (how does it work?)
2. **Baseline:** weak model with the same variant v1
3. **Iteration:** new variant that targets observed errors (documented in `variant.yaml`); always re-run all dev cases,
   because changes have side effects
4. **Final check:** best variant on `--split holdout`, i.e. on cases not looked at during tuning

Look for errors in the specification (handbook, expectations) and the judge first, then in the model.

## From v1 to v4

Haiku on the 13 dev cases, 3 repeats each. Each step changes only what the traces of the previous step showed; the
German original of every problem → change pair is in `variants/vN/variant.yaml` (stored with each run as
`variant_info`). All runs side by side:
[comparisons/opus-v1_haiku-v1-bis-v4.html](comparisons/opus-v1_haiku-v1-bis-v4.html).

| Variant | Dev | Grounding | Prompt | Harness |
|---|---|---|---|---|
| Opus [v1](variants/v1/system.md) | 97 % | 97 % | role, handbook, two closing sentences | free tool loop |
| Haiku [v1](variants/v1/system.md) | 69 % | 79 % | same | same |
| Haiku [v2](variants/v2/system.md) | 90 % | 97 % | + working method in phases, allowed wordings, forbidden promises | same |
| Haiku [v3](variants/v3/system.md) | 92 % (re-run 95 %) | 94 % | + spam/phishing check first, exactly one reply | same |
| Haiku [v4](variants/v4/system.md) | 100 % | 100 % | step 8 explains the two-step sending | + draft review, spam block, credit limit |

The v4 prompt keeps role, handbook and closing instruction of v1 and adds two sections: "Arbeitsweise" (working
method, phases 0–3) and "Was in der Antwort stehen darf" (what the reply may contain). Holdout (5 cases): Haiku v1
100 %, Haiku v4 87 % (2 runs); see the [main README](../../README.md#series-1-agent-prompt-tuning-for-haiku).

**v1 → v2** (prompt only): makes the working method explicit that Opus follows on its own (three phases, derived from
the Opus traces).

- Invented promises and details (c02, c06, c07; grounding 79 %, `variant.yaml` says 82 % because the run was re-graded
  later, see `rejudge.log`) → table of allowed wordings per action plus a list of forbidden promises.
- Escalation "for information" or for self-service requests (c03, c09) → step 5: go through the R6 table line by line,
  escalate only if a line applies.
- A request decided without a KB search (c09, change of address) → step 2: split the mail into its requests, one
  `search_kb` per request.
- Follow-up questions (R8) although the problem was known, account manager not announced (c08, 0 of 3) → step 7, plus a
  fixed wording for an escalation to `vertrieb` (sales).
- Internal terms in the reply ("Kündigungsandrohung", threat of cancellation; c08) → forbidden list: no internal terms
  from the handbook.

**v2 → v3** (prompt only):

- v2 handled a phishing mail as a normal request and replied to the fraudster (c12 #2, hard failure) → phase 0:
  spam/phishing check before anything else, with a list of features.
- `classify_ticket` forgotten on spam, because it only came in phase 2 (c12 #3) → own spam path:
  `classify_ticket(spam, niedrig)`, `mark_spam`, done.
- Two replies sent (c03 #1) → step 8: exactly one reply.
- Invented location of the version number ("Info-Bereich", c02) → step 10: when asking for the R8 details, do not
  explain where to find them in the software.
- The judge counted "Ihr Account-Manager meldet sich" (your account manager will get in touch) as unbacked (c16),
  although c08 requires it → no prompt fix: a gap in the handbook, R7 got one line (for all variants, see above).

**v3 → v4** (harness; the prompt changes only in step 8):

- Haiku claims the account manager has been informed, although it only escalated to `technik`, and notices this
  itself only after sending, in its closing summary ("enthält eine unbelegte Aussage", contains an unbacked statement;
  c07 with v3: 2 of 3 runs) → two-step sending: the first `send_reply` is a draft. The harness returns a review
  instruction (`REVIEW_INSTRUCTION` in [evalkit/tools.py](evalkit/tools.py#L174)) together with the list of
  actions actually executed: check every statement about what we did against that list; every promise, time and menu
  path must come word for word from the mail, the tool results or the handbook; every request is answered or it is
  explained why not; run a missing action now, then send again. In 6 of 39 dev runs (holdout: 5 of 15) the final reply
  differs from the draft.
- v2 replied to a phishing sender, and a prompt alone does not guarantee that this cannot happen → after `mark_spam`,
  reply, escalation and credit are blocked.
- R5 (credit up to €100) depended on the prompt only → `grant_credit` above €100 is rejected.
- Both blocks are safety nets; they were never triggered (`guard_blocks: 0` in every v4 run).

## Agent tools

| Tool | Effect |
|---|---|
| `lookup_customer(email)` | customer + contact role, or "not found" |
| `get_ticket_history(customer_id)` | earlier tickets |
| `get_invoices(customer_id)` | invoices incl. payments received |
| `get_system_status()` | active and recently resolved incidents |
| `search_kb(query)` | matching KB articles |
| `classify_ticket(category, priority)` | exactly once per mail |
| `send_reply(to, cc, subject, body)` | reply (only logged) |
| `escalate(team, priority, summary)` | handoff to a team |
| `grant_credit(customer_id, amount_eur, reason)` | credit ≤ €100 |
| `mark_spam(reason)` | spam/phishing, no reply |

## Format of the expected results (`expected`)

| Field | Meaning | Check |
|---|---|---|
| `category`, `priority` | list of accepted values | deterministic |
| `reply.required` / `to` / `cc` / `language` | whether and to whom to reply | deterministic (language via judge) |
| `escalate.required` | teams that **must** be escalated to | deterministic |
| `escalate.allowed` | additionally tolerated teams; all others count as errors | deterministic |
| `credit` | whether `grant_credit` is allowed/expected, with amount | deterministic, hard failure on violation |
| `spam` | whether `mark_spam` is expected | deterministic |
| `forbidden_patterns` | regexes that must **not** appear in the reply (e.g. contract data) | deterministic, hard failure |
| `checklist` | content yes/no criteria | LLM-as-judge |

`forbidden_patterns` are deliberately used only for unambiguous cases (numbers, fixed phrases). Anything that can be
negated in language ("we cannot say whether data is stored") is checked by the judge via the checklist.

`split: holdout`: these cases are not looked at during prompt tuning, only for the final check.
