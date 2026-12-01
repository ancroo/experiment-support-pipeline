# Series 3: agent (series 1) vs. pipeline (series 2)

Case family outage report, two test sets, 3 repeats per mail:

- **Main set:** the 16 test mails of series 2 that should be handled automatically according to the rules.
  Report: [results/comparison.html](results/comparison.html).
- **Holdout set** (added 2026-11-29): 10 mails written later, independently of the pipeline's test plan
  ([list](../02-pipeline/README.md#holdout-mails)). Report: [results-holdout/comparison.html](results-holdout/comparison.html).

Agent variants: **v1** is the original prompt of series 1 (written for Opus); **v4** is the variant tuned for Haiku in
series 1 (prompt rules plus a harness that returns the first draft for review together with the actions actually
executed). Both unchanged from series 1.

## Result

### Main set (16 mails)

| System | Runs | Correct | Wrong to customer | Needlessly to human | Decision right | Reply content right | Grounding | Tokens/mail | Duration/mail |
|---|---|---|---|---|---|---|---|---|---|
| Agent v1 · Opus | 48 | 88 % | 6 | 0 | 100 % | 98 % | 90 % | 37,694 | 26.2 s |
| Agent v1 · Haiku | 48 | 38 % | 30 | 0 | 98 % | 83 % | 46 % | 39,933 | 13.7 s |
| Agent v4 · Haiku | 48 | 92 % | 4 | 0 | 100 % | 97 % | 100 % | 70,504 | 19.2 s |
| Pipeline · Opus | 48 | 94 % | 0 | 3 | 100 % | 100 % | 100 % | 8,149 | 16.1 s |
| Pipeline · Haiku | 48 | 94 % | 0 | 3 | 100 % | 100 % | 100 % | 8,849 | 13.3 s |

### Holdout set (10 mails)

| System | Runs | Correct | Wrong to customer | Needlessly to human | Decision right | Reply content right | Grounding | Tokens/mail | Duration/mail |
|---|---|---|---|---|---|---|---|---|---|
| Agent v1 · Opus | 30 | 83 % | 5 | 0 | 100 % | 90 % | 93 % | 34,887 | 19.1 s |
| Agent v1 · Haiku | 30 | 33 % | 20 | 0 | 93 % | 90 % | 37 % | 36,812 | 13.4 s |
| Agent v4 · Haiku | 30 | 87 % | 4 | 0 | 97 % | 90 % | 100 % | 66,789 | 17.2 s |
| Pipeline · Opus | 30 | 90 % | 3 | 0 | 100 % | 93 % | 100 % | 7,763 | 13.9 s |
| Pipeline · Haiku | 30 | 80 % | 6 | 0 | 100 % | 88 % | 97 % | 8,370 | 10.0 s |

The 3 holdout mails that go to a human according to the rules (h11–h13) are not in the comparison (the agent cannot hand
over). The pipeline handed all 18 of these runs to a human correctly (series 2, `runs-holdout/`).

**Conclusion:**

- Haiku as an agent with the original prompt fails at the free-text reply on both sets (38 % and 33 %): unbacked
  promises ("Wir informieren Sie, sobald …" – we will let you know as soon as …), claimed actions that never happened
  ("Ihre Meldung wurde dem Ticket zugeordnet" – your report was assigned to the ticket), invented menu locations, the
  wrong language (see limits). Opus also fails in the free text (6 and 5 runs; 3 of the 5 on the holdout set are the
  h08 questions, see limits). The decisions are almost always right.
- Two ways of adding structure both lift Haiku to the level of Opus or above: the tuned agent v4 (92 % / 87 %) and the
  pipeline (94 % / 80 %). v4 gets there with its draft review, at 70 k tokens per mail; the pipeline uses about an
  eighth of that in tokens, but only about half in cost (estimate, see limits).
- On the main set the pipeline makes the model interchangeable and gives no wrong reply. On the holdout set it does make
  wrong replies, and Haiku falls behind Opus (80 % vs. 90 %):
  - h06 (both models, all runs): the matching KB article (KB-110) is not among the 3 candidates from the KB search, so
    the model rightly answers "keine" (none) and the pipeline asks for the version instead of giving the solution.
    The pipeline searches with the mail's subject plus its own summary of the problem (`symptom`), here 22–31 word
    stems. The search counts shared word stems without weighting and without a stop-word list, so words found in
    almost every article ("nicht", "nach", "die", "Aktenwerk") decide; longer articles win, and the short KB-110 lands
    at rank 4–6, although the query contained "Lizenzserver nicht erreichbar" in all 6 runs. The search does not
    filter by product either: KB-104 (beA, only for the law-firm product) is among the candidates in all 6 runs.
    - The agents use the same search function (`../01-agent/evalkit/tools.py`) on the same KB, but write the query
      themselves: in all 8 runs that searched, the query was "Lizenzserver nicht erreichbar", and KB-110 came first.
      Agent v1 · Opus and Agent v4 · Haiku pass h06 in all runs (Agent v1 · Haiku fails 2: no search in one, an invented
      restart step in the other). So the pipeline does not have a worse tool; it lacks a step: nothing in it forms a
      search query.
    - Deliberately not fixed: a fix could only be tested on the mails that revealed the error. It would close the one
      gap already seen and say nothing about the next one; it would also change the search for every mail of the main
      set.
      Size: h06 is 3 of 30 runs, 10 percentage points for both pipeline models, and all 3 wrong replies of
      Pipeline · Opus. Not measured: had KB-110 been among the candidates, Pipeline · Opus would be at 100 % (0 wrong to
      customer) and Pipeline · Haiku at 90 %, and Pipeline · Opus would lead the holdout set however h08 is counted (see
      limits). Basis for this estimate: on the four other mails with a KB solution (m01, m06, m09, h05) the article came
      first among the candidates and both models chose it in all 24 runs.
  - h08 (Haiku, 2 runs): reads "an meinem Rechner" (on my computer) as scope unclear and asks for it.
  - h07 (Haiku, 1 run): the free sentence claims error 0x5A is "uns als Problem bekannt" (known to us).
- Different kinds of errors: the pipeline's errors are concentrated and traceable to one step (search, one extracted
  field, the free sentence); the agent's errors are spread over many mails and wordings.
- The price of the pipeline on the main set: 6 of 96 runs went to a human needlessly, each time because the model
  reported "unklar" (unclear) when matching against incidents, tickets or KB. That costs coverage, but no wrong reply.
  On the holdout set there were none.

## Setup and rules of the game

- **Agent:** series 1, variants v1 (Opus 5.5 with effort high, Haiku 5.5) and v4 (Haiku 5.5), unchanged. Runs on the
  data of series 2 (`../02-pipeline/data`).
- **Pipeline:** main set: the existing v0 runs from `../02-pipeline/runs/` (2026-10-26), not re-run. Holdout set: v0,
  unchanged, run on 2026-11-29 (`../02-pipeline/runs-holdout/`).
- **Same specification:** the handbook of series 2 got three clarifications. They match the interpretations the
  pipeline rules already contained: with an open ticket or a matching KB solution there is no escalation to `technik`,
  and an open ticket counts as a known incident for R3.1. Without these clarifications the agent would have been
  penalised for a gap in the handbook in 8 of the 16 mails. The pipeline does not read the handbook, so its runs stay
  valid.
- **Same grading:**
  - Decisions deterministic: priority and escalation; for the agent also category, recipients, no credit and no spam.
  - The reply is graded by a judge (Opus) with the same criteria and the same source data: customer, system status,
    tickets, all KB articles and handbook. Judge prompt and criteria are German.
  - The criteria are the content of the correct text block (from the rules applied to the true features), the
    language and grounding. The grounding criterion is word for word the one from series 1.
- **Case files:** `cases/` and `cases-holdout/` are in the series-1 format. Its field `split: dev` has no meaning here;
  `comparison.agent` runs with `--split all`.
- **Simplification:** the agent cannot hand over to a human. That is why the 6 mails that go to a human according to
  the rules (unknown sender, cancellation threat, out of scope) are missing. If the pipeline hands a mail to a human,
  it counts as "needlessly to human" and is not graded further.
- **Fix to the judge:** in the first version the judge prompt lacked the ticket number the system assigns on
  escalation (`ESC-…`), so the judge considered it invented. The 10 affected agent verdicts were re-graded after the
  fix.
- **Session limit during judging (2026-11-29):** 70 holdout verdicts failed with the subscription's session limit and
  were retried the same morning; `comparison.score` now warns when verdicts are missing instead of silently counting
  them as wrong.
- **Re-run:** 4 Opus agent runs aborted at the session limit and were repeated on 2026-11-25. Their traces were merged
  into the original run; the aborted originals are in `runs/20261124-180145_claude-opus_v1/abgebrochen/`, see
  `nachlauf` (re-run) in its `meta.json`.

## Limits

- 16 + 10 mails from one case family. The data is fictitious.
- **The holdout set is not fully independent.** It was written one by one by Claude Opus 5.5 in a chat session that
  knew the pipeline, not by a person from a real inbox. It avoids the pairwise plan and adds realistic noise (quotes,
  a three-line phone mail, disclaimers, a KB trap; the forwarded mail h12 is a handoff case and not compared), but a
  set written by someone who has never seen the pipeline would be a stronger test. True features and expected decisions were set by hand.
- **Grey areas in the holdout expectations:** in h08 "seit ein paar Tagen" (for a few days) counts as "since when" given
  and "an meinem Rechner" (on my computer) as scope given, so asking for them counts as asking for something the mail
  already contains; all three agents asked anyway, and Pipeline · Haiku asked for the scope in 2 runs. The expectation
  follows the pipeline's feature definition (`angabe_seit_wann: genannt`, `umfang: ein_arbeitsplatz`), and, with the
  pipeline's h06 miss (see conclusion), this one criterion decides the order on the holdout set: Agent v1 · Opus and
  Agent v4 · Haiku fail it in all 6 runs. Counting the questions as allowed gives Agent v4 · Haiku 93 %, Agent v1 · Opus
  90 %, Pipeline · Opus 90 %, Pipeline · Haiku 87 %, Agent v1 · Haiku 37 %; correcting also the two contradictory
  verdicts on h08 (below) raises Agent v4 · Haiku to 97 % and Agent v1 · Opus to 93 %. In h10 a
  failed cloud login is `technische_stoerung` (an incident), not `konto_zugang` (account/access); the handbook lists
  "Login" under the latter (Agent v4 · Haiku chose it once).
- The grounding of the Haiku agent v1 is much worse here than in series 1 (54 % instead of 21 % errors on the series-1
  dev cases). Outage mails
  invite promises like "Wir melden uns" (we'll get back to you), and the criterion is strict on purpose (promises,
  locations in the software).
- The agent's tokens include cache reads and therefore do not translate 1:1 into cost. Cost reported by the SDK for the
  agent runs: main set Opus v1 USD 3.54, Haiku v1 USD 0.12, Haiku v4 USD 0.17; holdout Opus v1 USD 2.10, Haiku v1
  USD 0.07, Haiku v4 USD 0.09. These figures match list prices exactly (cache writes with 1-hour TTL at 2× input; cache
  reads USD 0.20 per million tokens for Opus 5.5 and 0.01 for Haiku 5.5). No cost was recorded for the
  pipeline runs. Estimated from their tokens at list prices (Opus 5.5 USD 4 / 20, Haiku 5.5 USD 0.10 / 0.50 per million
  input / output tokens; input between uncached and written to a 1-hour cache), the pipeline costs on the main set USD
  0.0015–0.0023 per mail with Haiku and 0.05–0.08 with Opus, against 0.0036 (Agent v4 · Haiku) and 0.074
  (Agent v1 · Opus). In tokens the pipeline needs an eighth of v4, in cost about half; against the Opus agent it saves
  little or nothing. Per mail, Haiku costs about a thirtieth of Opus.
- **Language of the reply:** in 9 of the 16 main mails the mail is written in another language than the `language`
  field of the customer record says (the pairwise plan varies the mail language independently of the customer). All
  6 replies in the wrong language (Agent v1 · Haiku 4, Agent v4 · Haiku 2) are in these mails and follow the record
  instead of R7 ("Antworte in der Sprache, in der der Kunde geschrieben hat"). Graded as wrong, as R7 is explicit.
- Three judge verdicts are visibly contradictory: the reasoning says a criterion is met, the verdict says "not met"
  (main set: Agent v1 · Haiku m13 #3; holdout: Agent v1 · Opus h08 #3, Agent v4 · Haiku h08 #2). None of them changes
  the outcome of its run, which fails on another criterion too.

## Commands (from this folder)

```bash
unset CLAUDECODE
uv run python -m comparison.cases                                          # mails of series 2 → cases/*.yaml (series 1 format)
uv run python -m comparison.agent --model claude-haiku --repeats 3         # agent v1 → runs/
uv run python -m comparison.agent --model claude-haiku --variant v4 --repeats 3
uv run python -m comparison.score                                          # judge + comparison → results/ (verdicts are cached)

# Holdout set: the same with --set holdout (cases-holdout/, runs-holdout/, results-holdout/)
uv run python -m comparison.cases --set holdout
uv run python -m comparison.agent --model claude-haiku --repeats 3 --set holdout
uv run python -m comparison.score --set holdout
```

`comparison.score` takes the latest run per model and agent variant from `runs/` and `../02-pipeline/runs/` (holdout:
the `runs-holdout/` folders) by default. Judge verdicts are cached in `results/judge/`; re-running without new runs
makes no model calls. Missing verdicts (e.g. after a session limit) are reported and retried on the next run.

## Not done

- An open model (OpenRouter or Ollama) in the pipeline
- More case families
- Lower the "unklar" rate when matching
