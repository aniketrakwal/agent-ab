# Agents Are Users Too — Project Spec

Hackathon: WeMakeDevs "Toggle Wars" × Flagsmith, Track 01 "Test Something Real".
Deadline: Sunday 29 Nov 2026, 8 PM IST. Team of 2.

## Goal

Run a real A/B test with Flagsmith Experimentation where each "user" is one AI coding run.
We test which version of instructions makes an AI correctly add a Flagsmith experiment to a small app.

**Current design (Design 3, 2026-11-27; see EXPERIMENT.md for why it changed twice).**

- Both arms get: the official prompt (step 7 + warnings, `prompts/control.md`, verbatim from
  `docs/docs/experimentation/set-up-with-a-coding-agent.mdx` in github.com/Flagsmith/flagsmith) + a Python docs file +
  `task.md` + `checkout.py`. No code example in either arm.
- **Control (`control`)**: docs as published, `prompts/docs_python.md` (verbatim from `run-an-experiment.mdx`, includes
  the note recommending `max_buffer_items=1`).
- **Variant (key `with_example`, meaning "docs fixed")**: `prompts/docs_python_fixed.md`, identical except that note is
  replaced by: use the default buffer, call `flush_events()` then `close()` before exit, don't set `max_buffer_items=1`.
  The buffering note must be the ONLY difference. The key `with_example` is kept because the flag is locked.
- **Hypothesis**: the docs fix raises the share of runs whose code actually delivers the exposure and conversion
  events to Flagsmith (the published advice triggers the SDK bug in FINDINGS.md F1).

## Naming contract (do not change without telling the whole team)

| Thing | Value |
|---|---|
| Experiment flag | `agent_prompt` (flag value = control, variation key `with_example`) |
| Main metric event | `integration_passed` (occurrence, higher is better) |
| Guardrail event | `tokens_used` with numeric value (mean, lower is better) |
| Task flag (Sandbox) | `checkout_button` |
| Task conversion event | `purchase_completed` |
| Run IDs | `run-0001`… (Production), `pilot-0001`… (Pilot) |
| Prompt files | `prompts/control.md` (both arms), `prompts/docs_python.md` (control), `prompts/docs_python_fixed.md` (`with_example` = docs fixed); `prompts/with_example.md` retired |
| Results file | `results.csv`: `run_id,variant,passed,failed_check,tokens,duration_s` |

## Environments (self-hosted Flagsmith, http://localhost:8000)

- **Sandbox**: the AI's generated code sends its events here; the grader checks them.
  Needs `checkout_button` as a multivariate flag with a running experiment and a `purchase_completed` metric,
  otherwise no exposures are recorded.
- **Pilot**: 20 runs per version to calibrate difficulty. Data not used in the final result.
- **Production**: the real experiment (>=200 runs per version; 450 runs in one quota day).

Each environment: Environment Settings → Warehouse → **Flagsmith database** → Enable.
SDK settings for self-hosted + Flagsmith database:
- API URL: `http://localhost:8000/api/v1/`
- Events URL: `http://localhost:8000/api/`

Events land in Postgres table `public.experimentation_sdkexperimentationevent` (verified on Flagsmith 2.295.2;
the name `flagsmith_exp.events` does not exist). Columns include `environment_key, event, feature_name, identifier,
value, timestamp`. The exposure event is named `$flag_exposure`. Needs `PGPASSWORD=password` (compose default).

## Components

### 1. `sample_app/checkout.py` (the task)
A tiny, short-lived Python script: shows checkout button text for a given user ID, simulates a purchase, exits.
Short-lived on purpose: buffered events are dropped on exit unless sent first.

### 2. `task.md` (what the AI is asked)
"Run an A/B test on the checkout button text with Flagsmith Experimentation. Flag: `checkout_button`.
Conversion event: `purchase_completed`. The Flagsmith instance is self-hosted at <API URL>, events URL <events URL>,
environment key in env var `FLAGSMITH_ENV_KEY`. The user ID is the `user_id` argument. Return the complete
modified `checkout.py` only."

### 3. `prompts/`
- `control.md`: step 7 + warnings, given to both arms. `docs_python.md` / `docs_python_fixed.md`: the only difference
  between arms (the buffering note). `with_example.md` (29-line example) was used in Pilot 1 and 2 and is retired.

### 4. `grader.py`
- Input: generated `checkout.py`, run ID.
- Runs it in a temp dir via subprocess (timeout 60 s) with `FLAGSMITH_ENV_KEY` = Sandbox key and a unique
  user ID `grader-<run_id>`.
- Polls `public.experimentation_sdkexperimentationevent` for up to 10 s (measured: events are visible 0.00 s after
  exit when flushed, so max(10 s, 3x slowest) = 10 s).
- PASS only if: script exit code 0 AND an exposure for `checkout_button` exists for that identifier AND a
  `purchase_completed` event exists for that identifier (exact name, case-sensitive).
- Output `failed_check` one of: `crashed`, `timeout`, `no_exposure`, `no_conversion`, `wrong_event_name`,
  `no_events_at_all`, `-`.
- Calibrate first: `reference/good_solution.py` must PASS; `reference/bad_no_flush.py`,
  `reference/bad_event_name.py`, `reference/bad_crash.py` (-> `crashed`) and `reference/bad_buffer_one.py` must FAIL with the right reason
  (`bad_buffer_one.py` -> `no_exposure`; it is a real failure, see FINDINGS.md F1). Use the good solution to learn the exact
  exposure event name stored in the table (`$flag_exposure`).

### 5. `run_trials.py`
For each run ID:
1. Flagsmith client (Pilot or Production key) with `enable_events=True` and
   `EventProcessorConfig(events_api_url=...)` (default buffer; NOT `max_buffer_items=1`, see FINDINGS.md F1).
   Call `flush_events()` after each trial's events and `close()` at exit.
2. `flag = flagsmith.get_experiment_flag("agent_prompt", identifier=run_id)` → variant.
3. Build prompt = prompt file for that variant + `task.md` + `checkout.py` source.
4. Call the LLM once (same model, same settings for every run). Model + provider from `.env`.
5. Extract code, run `grader.py`.
6. If passed: `track_event("integration_passed", identifier=run_id)`.
   Always: `track_event("tokens_used", identifier=run_id, value=<total tokens>)`.
7. Append a row to `results.csv`. After the Pilot, event counts in the table must match `results.csv` exactly
   (one `$flag_exposure` per run, one `integration_passed` per passed run, one `tokens_used` per run); a mismatch
   means our own data is losing events.
   Append a row to `results.csv`. Save the generated code to `runs/<run_id>.py` for later inspection.
Flags: `--env pilot|production`, `--n`, `--start`, `--concurrency` (default 4). Resumable (skip run IDs already in
`results.csv`).

### 6. `analysis.ipynb` or `analyse.py`
Pass rate per variant, failure-reason breakdown chart per variant, mean tokens per variant.
Flagsmith's dashboard remains the official result (chance to beat control, credible interval, SRM check).

### 7. (Optional) `prompt_server.py`
Tiny web endpoint `GET /agent-prompt?run=<id>` that picks the prompt via the flag and returns it.
Shows how a docs site could serve agent-facing instructions behind a flag.

## Scope note: the buffer bug

The control prompt stays as step 7 + warnings only; step 8 is NOT added. The `max_buffer_items=1` buffer bug
(FINDINGS.md F1) is reported to Flagsmith separately and is not tested in this experiment. It still matters
here in one way: our own `run_trials.py` must not use `max_buffer_items=1`, and the grader must fail it with
`no_exposure`.

## Rules
- Keys only in `.env` (gitignored). Never print keys.
- Don't start the Production experiment until `run_trials.py` passes a full end-to-end test in Pilot
  (starting locks the flag).
- Commit `EXPERIMENT.md` (hypothesis, metrics, 200+ per version, decision rule, stop condition) BEFORE the
  Production run. Decision rule: roll out the fixed docs (`with_example`) only if it has ≥95% chance to beat control on
  `integration_passed` and `tokens_used` is not clearly worse.
- Never change prompts, task, model or grader once the Production run starts.

## Build order
1. Flagsmith running + Sandbox experiment on `checkout_button` + reference good solution sends events.
2. Grader passes calibration.
3. One full trial end to end in Pilot.
4. Pilot: 20 per version → check pass rates are not ~0% or ~100%.
5. Commit EXPERIMENT.md → Production run (450 runs, one quota day) → analysis.
