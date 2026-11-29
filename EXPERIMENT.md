# Experiment: does fixing one docs note make agents deliver Flagsmith events correctly?

> **Pre-registration**, committed as `d84b442` (2026-11-27 13:40:19 IST) before the Production run started. Changes made
> after that commit are listed under Deviations: D1 (a rule change, before the Production run) and D2 to D4 (notes on
> the execution, after it).

## Hypothesis
When an AI coding agent is given Flagsmith's Python docs, the docs' recommendation `max_buffer_items=1` for short
scripts makes the generated code lose its events (FINDINGS.md F1). Replacing that note with "use the default buffer,
call `flush_events()` then `close()` before the script exits, don't set `max_buffer_items=1`" raises the share of runs
whose code delivers both the exposure event and the conversion event to Flagsmith.

## Variant mapping (read this first)
The flag `agent_prompt` is locked once an experiment has run, so its variation KEYS are fixed. Their meaning changed
between designs. **Current meaning:**

| Flag variation key | Arm | Docs file given to the model |
|---|---|---|
| `control` | docs as published | `prompts/docs_python.md` (contains the `max_buffer_items=1` note) |
| `with_example` | docs fixed | `prompts/docs_python_fixed.md` (the note replaced) |

`with_example` no longer has anything to do with an example. It is only the variation key. Dashboard results labelled
`with_example` mean "docs fixed".

## Design
- Unit = one AI coding run, identified by `run-NNNN`. Each run is one single LLM call; the code it returns is graded.
- **Both arms receive** (in this order): the official prompt (step 7 + warnings of Flagsmith's agent prompt,
  `prompts/control.md`) + a docs file + `task.md` + the source of `sample_app/checkout.py`. The two docs files differ
  ONLY in the buffering note. The assembled prompts differ by nothing else (2 lines removed, 3 added). No code example
  in either arm.
- `task.md` is identical for both arms. It includes "The button text is the flag's `.value`." and "You are running
  non-interactively: treat your plan as confirmed and output the final code."
- **Model:** Gemini 3.5 Flash Lite (`gemini-3.5-flash-lite`) through Google's OpenAI-compatible endpoint, one request per
  run, same settings for every run (`max_completion_tokens` 4096, temperature not set, i.e. provider default).
- **Grader:** `grader.py` runs the generated `checkout.py` in a temp directory against the Sandbox environment (60 s
  timeout) and polls the events table for up to 10 s. PASS only if exit code 0 AND a `$flag_exposure` event for
  `checkout_button` AND a `purchase_completed` event (exact name) exist for `grader-<run_id>`. Calibrated on 7 reference
  programs, all classified correctly (`calibrate.py`).
- **Our own events are never lost:** `run_trials.py` uses the default buffer, calls `flush_events()` after each trial and
  `close()` at exit. Pilot tables matched `results.csv` exactly in all four pilots, and the same check must hold after
  Production (count of exposures, `integration_passed`, `tokens_used` per run).

## Metrics and decision rule
- **Primary: `integration_passed`** (occurrence per run, higher is better). Recorded for a run only if the grader passes it.
- **Guardrail: `tokens_used`** (mean per run, lower is better). Value = input + output tokens reported by the API.
- **Decision rule:** roll out the fixed docs only if there is a >=95% chance (Flagsmith's "chance to beat control") that
  the fixed arm beats control on `integration_passed`, AND `tokens_used` is not clearly worse.
- **"Not clearly worse", defined now:** the fixed arm's mean tokens is at most 110% of control's mean, and the Flagsmith
  dashboard does not show a >=95% chance that the fixed arm uses more tokens. (Pilot 4 for reference: 1673 vs 1614, +3.7%.) **Amended: the dashboard condition was dropped, see Deviations.**

## Sample size, run IDs, stop condition
- **Run IDs `run-0001` to `run-0400`, 400 runs, all in ONE Pacific quota day.** Flagsmith splits them at random,
  expected 200 / 200 (binomial sd about 10, so roughly 180 to 220 per arm). No arm is topped up to an exact count.
- Rate and quota: 12 requests per minute (about 35 minutes), at most 450 requests per Pacific quota day, a trial is only
  started if it can finish. The run starts AFTER the quota reset (13:30 IST), so all 400 fit in the same day.
- **Stop after 400 runs** (or the 450-request cap, whichever comes first). A run that errors before a result is written
  (e.g. an API failure) is retried under the SAME run ID; results are never edited, dropped or replaced.
- If an arm ends below 150 runs, record it as a deviation and do not extend into a second quota day.

## Rules once Production starts
- Prompts, docs files, `task.md`, model and settings, grader and `run_trials.py` do not change. Code and prompts are
  frozen at commit `f6c9d00`; `git status` must be clean (apart from `results.csv`, `runs/`, `llm_usage.csv`) before the run.
- The Production experiment is started only after this file is committed.

## Analysis plan
- Flagsmith's dashboard is the official result: chance to beat control, credible interval, and its sample ratio check.
- `analyse.py` (to be written before the run, from `results.csv`): pass rate per variant with counts, failure-reason
  breakdown per variant, mean tokens per variant, and the arm split.
- Expected shape, from the pilots: control near 0% (it follows the docs and loses its events), fixed docs near 100%.
  That is a strong, mechanism-driven effect; the experiment confirms it and measures it on a larger sample.

## Deviations
Changes to this pre-registration after it was committed (`d84b442`, 2026-11-27 13:40 IST), and things that went differently
from the plan. **D1** is a rule change, recorded before the Production run started and before any Production data
existed. **D2 to D4** describe what happened during execution and were recorded after the run finished; none of them
changes the design, the code, the prompts, the grader or the results.

### D1: the token guardrail is the 110% mean ratio only (2026-11-27)
- **What changed.** The decision rule's guardrail was "the fixed arm's mean tokens is at most 110% of control's mean, AND
  the Flagsmith dashboard does not show a >=95% chance that the fixed arm uses more tokens". The second condition is
  **dropped**. The guardrail is now only the 110% mean ratio, computed by `analyse.py` from `results.csv` (its "Token
  check" line).
- **Reason.** Flagsmith's experiment wizard allows only one primary metric (`integration_passed`), so `tokens_used` cannot
  be attached to the experiment and the dashboard cannot evaluate it. A condition that cannot be evaluated cannot be part of
  the rule.
- **Decision rule as it stands now.** Roll out the fixed docs only if (a) the Flagsmith dashboard shows a >=95% chance that
  the fixed arm beats control on `integration_passed`, AND (b) the fixed arm's mean `tokens_used` is at most 110% of
  control's mean per `analyse.py`.
- **What this costs.** The token guardrail is a point estimate with no uncertainty interval, so it is weaker than the
  original. `tokens_used` events are still recorded for every run and are still reported by `analyse.py`.
- **Unchanged.** Primary metric, hypothesis, design, run IDs `run-0001`..`run-0400`, stop condition and everything in
  "Rules once Production starts".

### D2: laptop freeze, restart and resume with 2 workers (2026-11-27)
- **What happened.** Production started with the default `--concurrency 4`; the first LLM request was at 16:23:42 IST.
  The laptop froze; the last logged LLM request before the freeze was at 16:39:29 IST, and the first after the resume was
  at 17:10:28 IST (a gap of 30 min 59 s). The last request of the run was at 17:30:31 IST. After the restart, Flagsmith was brought back with `docker compose up -d` (health
  check 200, events table intact). `results.csv` was intact: 177 rows (`run-0001`..`run-0178` except `run-0175`), no partial
  line, no duplicate IDs.
- **In flight at the freeze:** 4 runs (`run-0175`, `run-0179`, `run-0180`, `run-0183`) had made their LLM call but wrote no
  result. Their 4 requests count toward the quota (404 of 450 requests used, all in one Pacific quota day).
- **Resume.** The same command (`--env production --n 400`) with `--concurrency 2` to reduce load. Run IDs already in
  `results.csv` are skipped, so the 223 missing IDs, including the 4 in-flight ones, were run. Concurrency changes speed
  only; the 12 requests per minute cap was unchanged.
- **Unchanged.** Code, prompts, grader and settings were not modified (checked against `f6c9d00` before the start and
  before the resume). No run was dropped or replaced; final state is 400 rows, `run-0001`..`run-0400`, none missing.

### D3: duplicate SDK events, 9 runs, exact copies (2026-11-27)
- **What happened.** Most likely (inferred from the timestamps and the SDK's behaviour; the timeouts themselves were not
  logged): during the stall before the freeze, some event sends timed out on the client. The SDK keeps events after a
  failed send and sends them again, but the server had already stored them. Nine runs have extra copies: `run-0111`, `run-0112`,
  `run-0116`, `run-0117`, `run-0139`, `run-0145`, `run-0150`, `run-0155`, `run-0156`.
- **They are exact copies:** same identifier, event, value and event timestamp, collected 1 to 10 seconds apart, all in
  the minutes before the freeze. No run has conflicting values. The extra rows are 10 `$flag_exposure`, 3
  `integration_passed` and 7 `tokens_used`.
- **Raw counts in the Production events table:** 413 exposures, 206 `integration_passed`, 407 `tokens_used`. Collapsing
  exact copies gives 403, 203 and 400, against 400 runs, 203 passes and 400 token events in `results.csv`.
- **Effect.** `results.csv` and `analyse.py` do not use the events table, so the reported pass rates are unaffected. The
  rows were NOT deleted from Flagsmith; the experiment data is as recorded. Whether the Flagsmith dashboard counts
  identities or events is not verified here; if it counts events, the three duplicated `integration_passed` rows (all on
  passing runs of the fixed arm) would add 3 to its pass count. No duplicates occurred in any of the four pilots.
- **Integrity check, as pre-registered** ("Pilot tables matched `results.csv` exactly ... must hold after Production"):
  it holds on distinct events, apart from D4. It does not hold on raw row counts because of this deviation.

### D4: three double exposures from retried runs (2026-11-27)
- **What happened.** `run-0175`, `run-0179` and `run-0180` were in flight at the freeze. Their exposures had already been
  sent (another trial's flush on the shared client delivered them), but they wrote no result. As pre-registered, each was
  retried under the SAME run ID. The retry got the same variant (assignment is deterministic) and recorded a second
  exposure with a later timestamp, so each of the three has 2 distinct exposure rows. The exposure value matches the arm in
  `results.csv` in every case.
- **Results.** Each of the three has exactly one result, from the retry. The interrupted attempts' outputs were never
  graded or recorded. `run-0183` was also in flight, but its exposure never left the process, so it has a single exposure.
- **Selection.** The interruption was a machine freeze, not something about a run's output, so retrying these IDs does not
  favour either arm. Of the 3: `run-0175` is a control run; `run-0179` and `run-0180` are fixed-arm runs.
- **After collapsing exact copies, these 3 are the only per-run differences** between the events table and
  `results.csv`. All 400 identities have an exposure.

## History: what the pilots found, and why the design changed
Model for all pilots: Gemini 3.5 Flash Lite. All counts are for the Pilot environment.

### Pilot 1 findings and design change (2026-11-27)
`pilot-0001`..`pilot-0040`: official prompt (+ a 29-line example in one arm) + `task.md` + `checkout.py`, no SDK docs.

| Variant | Passed | Rate |
|---|---|---|
| control | 0 / 25 | 0% |
| with_example (example arm) | 15 / 15 | 100% |

- All 25 control failures were `crashed` from invented SDK APIs: 15x `ImportError: cannot import name 'Trait'`, 8x
  `'Identity'`, 1x `'IdentityTraits'`, 1x `TypeError` from an unsupported `Flagsmith(events_url=...)` argument.
- **Change:** control could not succeed. The official prompt tells the agent to follow a docs page, the model has no web
  access, so it invented an API. Both arms now also receive the Python docs sections (`docs_python.md`, verbatim).

### Pilot 2 findings and design change (2026-11-27)
`pilot2-0001`..`pilot2-0040`: Python docs (verbatim, with the `max_buffer_items=1` note) for both arms, example in one arm.

| Variant | Passed | Failures |
|---|---|---|
| control | 0 / 25 | 18 `no_events_at_all`, 6 `crashed`, 1 `no_exposure` |
| with_example (example arm) | 0 / 15 | 15 `no_exposure` |

- **40 / 40 runs used `max_buffer_items=1`**, because the docs recommend it. **34 / 40 lost data**: 18 sent nothing (no
  flush), 16 lost only the exposure (including all 15 that copied the example's `flush_events()` + `close()`). The other 6
  crashed on an invented attribute.
- Verified outside the grader: two of the programs run by hand, 3 times each, printed `Event buffer was full: dropped the 1
  oldest events` and lost the same events.
- **Change:** both arms scored 0% because the docs steer into the SDK bug, and an example cannot override that. The
  variable that matters is the docs advice itself. The example was dropped from both arms; the arms now differ only in
  the buffering note (`docs_python.md` vs `docs_python_fixed.md`).

### Pilot 3 findings and design change (2026-11-27)
`pilot3-0001`..`pilot3-0040`: the current design, before the `task.md` line.

| Variant | Passed | Failures |
|---|---|---|
| control (docs as published) | 0 / 24 | 16 `no_events_at_all`, 7 `crashed`, 1 `no_exposure` |
| `with_example` key (docs fixed) | 8 / 16 (50%) | 8 `crashed` |

- All 24 control programs used `max_buffer_items=1` and none passed. None of the 16 fixed programs used it; all 16 called
  `flush_events()` and `close()`.
- **15 of 40 runs crashed, all from invented `Flag` attributes:** `flag.value_as_str` (6), `flag.value_str` (5),
  `flag.value_as_string` (4); control 7/24, fixed 8/16. Cause, ours: the pasted docs never show how to read a flag's value.
- Among runs that did not crash: fixed docs 8 / 8 passed, control 0 / 17.
- **Change:** one line added to `task.md` for BOTH arms: "The button text is the flag's `.value`."

### Pilot 4 findings (2026-11-27)
`pilot4-0001`..`pilot4-0040`: the final design, with the `task.md` line.

| Variant | Passed | Failures | Mean tokens |
|---|---|---|---|
| control (docs as published) | 0 / 27 | 25 `no_events_at_all`, 2 `no_exposure` | 1614 |
| `with_example` key (docs fixed) | 13 / 13 | none | 1673 |

- **0 of 40 crashed.** The `task.md` line removed the invented-attribute crashes. All 27 control programs used
  `max_buffer_items=1`; none of the 13 fixed programs did, and all 13 called `flush_events()` and `close()`.
- Pilot-environment table counts matched `results.csv` exactly (40 exposures, 13 `integration_passed`, 40 `tokens_used`),
  no per-run mismatches.
- **No new problem of our own making found.** Not changed after this pilot.
- **Arm split check.** The four pilots together split 101 control / 59 fixed (63%), not 50%. We tested it: the allocation
  evaluates to 49.3% control over 600 probe identities, 51.0% over `run-0001`..`run-0400`, 48.9% over 20 further
  families of the same ID shape (only 2 of 20 reached 24+ control of 40, as all four pilots did), and evaluation
  reproduces every pilot row. We treat the pilot skew as chance. Production uses a different environment, so its exact
  split cannot be predicted from Pilot; Flagsmith's sample ratio check is the safeguard.

## Choices made while building the prompts
- **"Warnings" section.** The source prompt document has no section titled "warnings". We use its "After it runs" list of
  common causes of failure (source lines 124-131).
- **Step 7 left verbatim**, including "as the page shows for this SDK". Step 8 is not included (its Python advice is the
  same `max_buffer_items=1`).
- **Docs text copied verbatim** from `docs/docs/experimentation/run-an-experiment.mdx` (Python content only, source line
  numbers in the file header). The only edit anywhere is the buffering note in `docs_python_fixed.md`.
- `prompts/with_example.md` (the 29-line example) was used in Pilot 1 and 2 and is retired.

## Limitations
- **Prompt only.** One prompt, one reply. No tools, no shell, no iteration, no ability to run or test its own code.
- **No web access.** It cannot open any page; we paste the Python docs sections in (verbatim apart from the one note).
- **One model** (Gemini 3.5 Flash Lite). It often invents SDK details; results may not hold for stronger models or full
  coding agents. Pilots 1-4 are not part of the result.
- **One task.** A tiny Python script on one SDK. A docs fix that works here may not carry over to other apps or languages.
- **Large expected effect.** The pilots suggest near 0% vs near 100%, so the result may look more dramatic than it would
  with a harder task. It measures one docs note, not docs quality in general.
- **The SDK bug is a race** (FINDINGS.md F1): the exposure is dropped when the next event is tracked before the sender
  thread has taken it. The fixed docs avoid it; they do not remove it. The bug is reported to Flagsmith separately.
- `duration_s` in `results.csv` includes rate-limiter waiting, so it is not model latency and is not analysed.
