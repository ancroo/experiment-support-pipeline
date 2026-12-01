# Support inbox: agent vs. decomposed pipeline

Can a task that a strong model (Claude Opus) handles well as an agent be restructured so that a smaller, cheaper model
(here: Claude Haiku) does it reliably?

The test object is the support inbox of a fictitious German software company ("Aktenwerk", software for law firms and
medical practices; no relation to existing companies of that name). Test mails, the support handbook, the knowledge
base, prompts, judge criteria and the model's replies are therefore **German on purpose**; so are the data field names
that are part of a prompt or of stored runs.
Code, documentation and reports are English. English one-liners per test case are in the series READMEs
([series 1](experiments/01-agent/README.md#test-cases), [series 2](experiments/02-pipeline/README.md#test-mails)).

## Result in short

As an agent with the original prompt, Haiku decides support mails correctly but fails at the free-text reply (invented
promises, claimed actions, wrong language): 38 % correct against 88 % for Opus. Structure lifts Haiku to the level of
Opus, either as a tuned agent with draft review (92 %, at 70 k tokens per mail) or as a decomposed pipeline with rules
in code and text blocks (94 % with Haiku and with Opus, 0 wrong replies, the other 6 % needlessly handed to a human;
9 k tokens per mail, about half the cost of the tuned agent). On 10 mails written later, outside the pipeline's test
plan, the pipeline also makes mistakes (Haiku 80 %, Opus 90 %), mostly on one mail: it searches the knowledge base with
its own summary of the mail and misses the matching article, which the agents find with the same search because they
query the error message. Whether it stays ahead of the agents there depends on one mail with a debatable expectation.
Not tested: open or self-hosted models, other kinds of mail.

## Setup

| | |
|---|---|
| Hardware | none local; scripts run on a laptop, models are called through the Claude Agent SDK |
| Software | Python 3.12, `claude-agent-sdk` 0.2.174 (Claude Code subscription login), `openai` 3.37.0 (only for OpenRouter/Ollama, unused in the published runs), `pyyaml` 6.0.3, pinned in `uv.lock`; the SDK bundles Claude Code 2.1.310. These were the newest releases on 2026-10-25, when the experiment started; the environment was rebuilt on 2026-11-26 with the same pins although newer releases existed (e.g. `claude-agent-sdk` 0.2.189). So all runs probably used these versions; the version per run was not recorded, and the runtime did not behave identically across series (see limits) |
| Models | `claude-opus-5-5` (effort `high`), `claude-haiku-5-5` |
| Judge | `claude-opus-5-5` (effort `high`), German criteria, sees the same source data as the system under test |
| Parameters | SDK defaults (no temperature or seed set), 3 repeats per mail; Claude Code tools, memory and CLAUDE.md files disabled (see `isolation` in each `meta.json`). `CLAUDE_CODE_OVERRIDE_DATE=2026-10-26` was set but did not take effect: the models still saw the real date, as their thinking shows; every reply uses the handbook's date 26.10.2026, none contains the real date. Exception: the four series-1 dev runs of 2026-10-25 morning (Opus v1, Haiku v1–v3) ran before this isolation existed, see [series 1](experiments/01-agent/README.md#commands) |
| Date | series 1: 2026-10-25 · series 2: 2026-10-26 · series 3: 2026-11-24/25, agent v4 and holdout set 2026-11-29 |

### The two approaches

Both get the same mail, the same customer data, system status, tickets and knowledge base, and must follow the same
support handbook (priority, escalation, follow-up questions, what a reply may say).

- **Agent** (series 1): one model gets the full handbook in its system prompt and tools (`lookup_customer`,
  `search_kb`, `classify_ticket`, `escalate`, `send_reply`, …). It decides everything itself and writes the reply
  freely. Variant **[v1](experiments/01-agent/variants/v1/system.md)** is the original prompt (about 35–40 k tokens
  per mail); variant **[v4](experiments/01-agent/variants/v4/system.md)** was tuned for Haiku in series 1: rules for
  the wording plus a harness that returns the first draft for review together with the actions actually executed
  (about 67–70 k tokens per mail). How v1 became v4: [series 1](#series-1-agent-prompt-tuning-for-haiku).
- **Pipeline** (series 2): the model only answers narrow questions with fixed answer values, and `unklar` (unclear) is
  always allowed. Code does the rest. About 8–9 k tokens per mail.

  | Step | Who | What |
  |---|---|---|
  | Extraction | LLM | features of the mail: scope, severity, details given, threat, tone, language, one-sentence symptom |
  | Candidates | code | active incidents, open tickets of the customer, top 3 KB articles |
  | Matching | LLM | per source: which candidate matches, `keine` (none) or `unklar` |
  | Rules | code | category, priority, escalation, follow-up question; any `unklar` → human |
  | Free sentence | LLM | 1–2 sentences of empathy/reference |
  | Reply | code | fixed text blocks + slots from the data + the free sentence |

  Details: [design note](experiments/02-pipeline/design/01-outage-report.md).

## Series

| Series | Approach | Status |
|---|---|---|
| [01-agent](experiments/01-agent/) | One agent with the full handbook and all tools decides everything itself; prompt/harness adapted iteratively for Haiku (v1–v4) | frozen |
| [02-pipeline](experiments/02-pipeline/) | Task decomposed: the LLM answers small, narrowly posed questions (extraction, matching), rules in code, reply from text blocks + one free sentence; "unklar" (unclear) → human | case family outage report, v0, unchanged since its first run; holdout mails added 2026-11-29 |
| [03-comparison](experiments/03-comparison/) | Agent v1 and v4 (series 1) vs. pipeline v0 (series 2) on the same outage mails, same data, same handbook, same judge | done (main and holdout set) |

## Results

### Series 3: agent vs. pipeline

Outage mails that the rules say should be handled automatically, 3 repeats each. **Main set:** the 16 mails of series 2.
**Holdout set:** 13 mails written later, after the pipeline was built and measured, without its test plan
([list](experiments/02-pipeline/README.md#holdout-mails)), of which 10 should be handled automatically and are compared
here; pipeline and agents unchanged.

| System | Main: correct | Main: wrong to customer | Holdout: correct | Holdout: wrong to customer | Tokens/mail (main) |
|---|---|---|---|---|---|
| Agent v1 · Opus | 88 % | 6 / 48 | 83 % | 5 / 30 | 37,694 |
| Agent v1 · Haiku | 38 % | 30 / 48 | 33 % | 20 / 30 | 39,933 |
| Agent v4 · Haiku | 92 % | 4 / 48 | 87 % | 4 / 30 | 70,504 |
| Pipeline · Opus | 94 % | 0 / 48 | 90 % | 3 / 30 | 8,149 |
| Pipeline · Haiku | 94 % | 0 / 48 | 80 % | 6 / 30 | 8,849 |

Full tables (decision, reply content, grounding, needless handoffs, duration): [series 3 README](experiments/03-comparison/README.md).

Terms:

- **Correct:** decision and reply right. **Wrong to customer:** answered automatically, but decision or reply wrong.
  The pipeline can also hand a mail to a human it should have answered ("needlessly to human", main set 3 of 48 per
  model, holdout none); that costs coverage, not correctness.
- **Decision:** priority and escalation (for the agent also category, recipients, no credit, no spam), checked by
  code. **Reply content:** the reply contains what the handbook requires for this case (judge). **Grounding:** the
  reply states nothing that is not backed by the data or the actions actually executed: no promises, no invented menu
  locations, no claimed actions (judge).

Observations:

- The agent's errors are almost all in the free text. Typical: "Wir informieren Sie, sobald …" (we will let you know as
  soon as …, a promise nobody made), "Ihre Meldung wurde dem Ticket zugeordnet" (your report was assigned to the ticket,
  which never happened), invented menu paths, a reply in the language of the customer record instead of the mail's.
  Opus also fails in the free text (6 and 5 runs; 3 of the 5 on the holdout set are the h08 questions below).
- Both kinds of structure help Haiku: the draft review of v4 brings grounding to 100 %, the pipeline leaves the model
  almost no free text. The pipeline needs about an eighth of v4's tokens, which is about half the cost (see below).
- On the holdout set the pipeline is no longer error-free:
  - h06, both models, all runs: the pipeline searches the knowledge base with the mail's subject and its own summary of
    the problem. The keyword search counts shared word stems without weighting, so words found in almost every article
    ("nicht", "Aktenwerk") decide, and the short matching article misses the top 3. The pipeline then asks for the
    version instead of giving the solution. The agents use the same search function, but query it with the error
    message ("Lizenzserver nicht erreichbar") and get the article first. The pipeline does not have a worse tool; it
    lacks a step that forms the search query.
    - Deliberately not fixed: a fix could only be tested on the mails that revealed the error, and it would change
      the search for the main set too. h06 costs both pipeline models 10 percentage points. Not measured: without this
      miss, Pipeline · Opus would be at 100 % (0 wrong to customer) and Pipeline · Haiku at 90 %
      ([details](experiments/03-comparison/README.md#result)).
  - Haiku only: reads "an meinem Rechner" (on my computer) as scope unclear and asks for it (2 runs); one free sentence
    claims an error code is known (1 run). Opus has neither, so on these mails the model is no longer interchangeable.
- With the h06 miss, one mail, h08, decides the order between pipeline and agents on the holdout set; without it,
  Pipeline · Opus would lead however h08 is counted. Agent v1 · Opus and Agent v4 · Haiku fail h08 in all 6 runs on the
  criterion "asks for nothing the mail already contains": they ask since when and on which workstation, although the
  mail says "seit ein paar Tagen" (for a few days) and "an meinem Rechner" (on my computer). Agent v1 · Haiku asks the same in all 3 runs, Pipeline · Haiku asks for the scope in 2 (see above).
  Counting these questions as allowed gives Agent v4 · Haiku 93 %, Agent v1 · Opus 90 %, Pipeline · Opus 90 %,
  Pipeline · Haiku 87 %; correcting also the two contradictory verdicts on h08 (see limits) raises the two agents to
  97 % and 93 %.
- The pipeline's errors are concentrated in single steps and can be traced in the trace (search, one extracted field,
  the free sentence); the agent's errors are spread over many mails and wordings.
- Cost: the SDK reports USD 3.54 (Opus v1), 0.12 (Haiku v1) and 0.17 (Haiku v4) for the 48 agent runs of the main
  set, which matches list prices exactly (cache writes with 1-hour TTL at 2× input; cache reads USD 0.20 per million
  tokens for Opus 5.5 and 0.01 for Haiku 5.5). For the pipeline runs no cost was recorded. Most of the agent's tokens
  are cheap cache reads, so the eighth in tokens is not an eighth in cost. Estimated from the
  pipeline's tokens at list prices (Opus 5.5 USD 4 / 20, Haiku 5.5 USD 0.10 / 0.50 per million input / output tokens;
  input between uncached and written to a 1-hour cache), the pipeline costs USD 0.0015–0.0023 per mail with Haiku and
  0.05–0.08 with Opus, against 0.0036 for Agent v4 · Haiku and 0.074 for Agent v1 · Opus. So it saves about half
  against v4 and little or nothing against the Opus agent. The big saving is the model: per mail, Haiku costs about a
  thirtieth of Opus.

Reports: [main set](experiments/03-comparison/results/comparison.html),
[holdout set](experiments/03-comparison/results-holdout/comparison.html).

### Series 1: agent, prompt tuning for Haiku

13 dev cases and 5 holdout cases (18 mail types, not only outages), 3 repeats each.

| Variant | Dev (39 runs) | Holdout (15 runs) |
|---|---|---|
| Opus v1 | 97 % | 100 % |
| Haiku v1 | 69 % | 100 % |
| Haiku v4 (tuned) | 100 % | 87 % |

**From v1 to v4.** Each step targets the errors seen in the traces of the previous one (Haiku, 39 dev runs;
[problem → change per step](experiments/01-agent/README.md#from-v1-to-v4)):

| Variant | Dev | Grounding | What changed |
|---|---|---|---|
| [v1](experiments/01-agent/variants/v1/system.md) | 69 % | 79 % | Starting point, written for Opus: role, full handbook, two closing sentences; no working method, no help with wording |
| [v2](experiments/01-agent/variants/v2/system.md) | 90 % | 97 % | Prompt: the working method Opus shows in its traces, written out in three phases (gather, decide, reply); one KB search per request; a table of allowed wordings per action and a list of forbidden promises |
| [v3](experiments/01-agent/variants/v3/system.md) | 92 % | 94 % | Prompt: spam/phishing check first, with its own short path (v2 had replied to a phishing mail); exactly one reply; no hints where to find things in the software |
| [v4](experiments/01-agent/variants/v4/system.md) | 100 % | 100 % | Harness (the prompt changes only in step 8): the first `send_reply` is a draft and comes back with a [review instruction](experiments/01-agent/evalkit/tools.py#L174) and the list of actions actually executed; spam block and credit limit enforced in code |

Opus v1 for reference: 97 %, grounding 97 %. v1 and v2 ran before a one-line handbook clarification, v1–v3 before the
model was isolated from Claude Code's context (v3 re-run with isolation: 95 %), so the steps are not strictly
comparable. All runs side by side: [comparison report](experiments/01-agent/comparisons/opus-v1_haiku-v1-bis-v4.html).

- Haiku almost always decides correctly (category, priority, escalation, credit: 0.5 % errors per check), but fails at
  the free-text reply: with v1 the judge found invented promises or claims in 7 of 33 replies (21 %).
- Fixes per observed case (v2, v3 in the prompt, v4 in the harness) raised dev from 69 % to 100 %, but not the holdout:
  overfitting, mainly through rigid wording rules. With only 5 holdout cases, the drop from 100 % to 87 % is 2 runs.
- General harness mechanisms (having the draft checked against the actions actually executed) work per class of errors.
- Grading: regex only for unambiguous cases (negations!); the judge is stable for clear cases and fluctuates for vague
  criteria → sharpen criteria instead of voting several times; check for gaps in the specification first.

## Limits and open points

- **Small sample:** 16 + 10 mails from one case family (outage reports) in the comparison; series 1 has 18 cases, of
  which only 5 are holdout. A difference of 3 runs is 10 percentage points on the holdout set. All mails were written
  by an LLM; customers, tickets and incidents are fictitious.
- **Home advantage of the pipeline.** Each point is documented, but all of them point the same way:
  - The test mails were generated along the feature dimensions the pipeline extracts.
  - The judge criteria for the reply are the content of the text block the pipeline's rules select.
  - Three clarifications were added to the handbook after the pipeline was built. They match the pipeline's
    interpretation; without them the agent would have been penalised in 8 of 16 mails for gaps in the handbook.
  - The holdout set reduces the first point, but it was written by Claude in a session that knew the pipeline, not by
    someone who had never seen it.
  - The expectation for holdout mail h08 counts "seit ein paar Tagen" and "an meinem Rechner" as details already
    given, as the pipeline's feature definition does. As measured, this one mail decides whether the pipeline or the
    tuned agent leads on the holdout set (see observations).
- **Isolation is incomplete.** The date override did not take effect (see setup), and Claude Code adds a note with the
  account's email address to the context that cannot be switched off; the address appears in no output.
- **Main set: runs a month apart.** The pipeline runs of the main set are from 2026-10-26, the agent runs from
  2026-11-24/29; on the holdout set all systems ran on 2026-11-29. Prompts, handbook and the v4 review text are
  identical (checked against the stored runs), the runtime was not: in series 1 (2026-10-25) the SDK cost of every
  mail is about USD 0.0003 higher than its reported tokens explain, in series 3 cost and tokens match exactly. The
  cause (SDK/CLI version, options or server side) was not determined.
- **The pipeline was built for one kind of mail.** Everything that is not an outage report goes to a human. The agent
  handles all kinds of mail (series 1); a pipeline needs design work per case family.
- **The agent cannot hand over to a human,** so the 6 mails that the rules send to a human (unknown sender, cancellation
  threat, out of scope) are left out of the comparison. In series 2 the pipeline handles them correctly.
- **Judge from the same model family:** Opus grades Opus and Haiku. Judge verdicts are stored with their reasoning in
  `experiments/03-comparison/results*/judge/`; three verdicts are visibly contradictory, none changes an outcome (see
  series 3 README).
- **"Smaller model" means Haiku only.** Open or self-hosted models (OpenRouter, Ollama) are prepared in the config but
  not measured.
- **Re-run:** 4 Opus agent runs aborted at the subscription's session limit and were repeated on 2026-11-25. Their
  traces were merged into the original run; the aborted originals are in
  `experiments/03-comparison/runs/20261124-180145_claude-opus_v1/abgebrochen/`, see `nachlauf` (re-run) in its
  `meta.json`.

## Files

| Path | Purpose |
|---|---|
| `experiments/01-agent/` | Series 1: harness (`evalkit/`), cases, data, prompt variants, runs with traces and reports |
| `experiments/02-pipeline/` | Series 2: pipeline code, design note, test mails, data, runs with traces |
| `experiments/03-comparison/` | Series 3: agent runs on the series-2 mails, scoring, cached judge verdicts, result tables; `*-holdout/` for the holdout set |
| `publications/` | Published texts, one file per medium, plus generated HTML |
| `build_html.sh` | Regenerates `publications/*.html` from the Markdown files (pandoc) |
| `pyproject.toml`, `uv.lock` | Shared environment for all series |

Unlike `_template/`, code and data live per series under `experiments/`; each series is self-contained, so changes to
one series do not alter another. Each run folder holds `meta.json` (model, prompts, isolation), `traces/` (every tool
call and reply), `summary.json` and, where generated, `report.html`.

## Reproduce

```bash
uv sync
unset CLAUDECODE                    # needed when started inside a Claude Code session

# Recompute the comparison tables from the stored runs and cached judge verdicts: no model calls, a few seconds
cd experiments/03-comparison
uv run python -m comparison.score
uv run python -m comparison.score --set holdout

# Re-run the models (uses the Claude Code login; about 15–30 s per mail and model)
uv run python -m comparison.agent --model claude-haiku --repeats 3                # agent v1 on the 16 mails → runs/
uv run python -m comparison.agent --model claude-haiku --variant v4 --repeats 3   # tuned agent v4
cd ../02-pipeline
uv run python -m pipeline.run --model claude-haiku --repeats 3              # pipeline on all 22 mails → runs/
uv run python -m pipeline.run --model claude-haiku --repeats 3 --set holdout  # 13 holdout mails → runs-holdout/
```

Agent and comparison take `--set holdout` as well. `comparison.score` takes the latest run per model and agent
variant; new runs need new judge verdicts (Opus, costs tokens). Commands for
each series, including series 1, are in the series READMEs. OpenRouter models need `OPENROUTER_API_KEY`.

## Publications

| Medium | Link |
|---|---|
| LinkedIn post | [Post](https://www.linkedin.com/posts/stefan-schmidbauer_ist-das-beste-modell-f%C3%BCr-einen-ki-agenten-share-7533560817129103361-HQMf/) |

## Related work

- [experiment-llm-determinism](https://github.com/ancroo/experiment-llm-determinism): why the same prompt at
  temperature 0 gives different answers. Background for the 3 repeats per mail here.

## License

MIT — see [LICENSE](LICENSE).

Private project, not part of any commercial offering; provided free of charge and as is, without warranty or support commitment.
