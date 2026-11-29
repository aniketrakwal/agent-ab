# Agents Are Users Too

**Following Flagsmith's published docs, AI agents' experiment integrations lose their data. We A/B-tested a one-line
docs fix with Flagsmith Experimentation.**

Built for WeMakeDevs "Toggle Wars" x Flagsmith, Track 01 "Test Something Real". Every "user" in the experiment is one
AI coding run, and the experiment runs on a self-hosted Flagsmith.

## Results

**With Gemini 3.5 Flash Lite, given Flagsmith's agent prompt and Python docs, 0 of 197 integrations delivered their
experiment data; with one line of the docs fixed, 203 of 203 did.**

![Pass rate and outcome breakdown by variant, 400 Production runs](results/production_chart.png)

"Delivered their experiment data" means the grader passed the run: the generated script exited 0 AND both the exposure
event and the `purchase_completed` event reached Flagsmith. All numbers below are copied from
[`results/summary.txt`](results/summary.txt), the output of `python analyse.py --prefix run-`.

**Variant key mapping.** The experiment flag `agent_prompt` was locked once an experiment had run, so its variation keys
could not be renamed. The key `with_example` was kept but **now means "docs fixed"**:

| Variation key | Arm | Docs given to the model |
|---|---|---|
| `control` | docs as published | `prompts/docs_python.md`, which recommends `max_buffer_items=1` |
| `with_example` | docs fixed | `prompts/docs_python_fixed.md`, the same text with that note replaced |

The only difference between the two docs files is the buffering note (2 lines vs 3 lines). Both arms get the same
official prompt, `task.md` and `checkout.py`. The fixed note says: use the default buffer, call `flush_events()` then
`close()` before the script exits, and don't set `max_buffer_items=1`, because events tracked back to back can be dropped.

**Pass rate (`integration_passed`), 400 runs, 95% Wilson interval**

| Arm | Runs | Passed | Pass rate | 95% interval |
|---|---|---|---|---|
| control (docs as published) | 197 (49%) | 0 / 197 | 0% | 0% to 2% |
| with_example key (docs fixed) | 203 (51%) | 203 / 203 | 100% | 98% to 100% |

**Outcomes per arm** (counts, share of the arm's runs)

| Outcome | control (docs as published) | with_example key (docs fixed) |
|---|---|---|
| passed | 0 (0%) | 203 (100%) |
| crashed | 2 (1%) | 0 (0%) |
| no_events_at_all | 189 (96%) | 0 (0%) |
| no_exposure | 6 (3%) | 0 (0%) |

`no_events_at_all` means the script exited without sending any event; `no_exposure` means the conversion arrived but the
exposure was dropped (the SDK race described below); `crashed` is a non-zero exit.

All 197 control programs set `max_buffer_items=1`; none of the 203 fixed programs did. (Counted from the generated
programs, not from `summary.txt`.)

- Per-run data, all 400 runs: [`results/results_production.csv`](results/results_production.csv)
- Example control failure (run-0001, `max_buffer_items=1`, no events sent): [`results/examples/control_run-0001_no_events_at_all.py`](results/examples/control_run-0001_no_events_at_all.py)
- Example fixed pass (run-0002, default buffer, `flush_events()` + `close()`): [`results/examples/fixed_run-0002_passed.py`](results/examples/fixed_run-0002_passed.py)

**Token guardrail** (`tokens_used`, input + output tokens per run)

| Arm | Mean | Median | n |
|---|---|---|---|
| control (docs as published) | 1616.3 | 1616 | 197 |
| with_example key (docs fixed) | 1670.7 | 1661 | 203 |

Pre-registered check: the fixed arm's mean tokens must be at most 110% of control's. 1670.7 / 1616.3 = **103.4%, PASS**.

**Flagsmith dashboard (the official result).** Screenshot of the Production experiment page, taken on 2026-11-29 (the
page itself says "As of 29 Nov 2026, 11:26 UTC"): [`results/dashboard_production.png`](results/dashboard_production.png).

| What the dashboard shows | Control | with_example key (docs fixed) |
|---|---|---|
| Users enrolled (exposures) | 197 | 203 |
| Occurrence rate, `integration_passed` | 0.0% | 100.0% |
| Delta, credible interval (95%), win probability | baseline | "Collecting data…", no value shown |

The exposure counts and rates match `results/summary.txt`. **The dashboard did not produce a chance to beat control, a
credible interval or a lift:** it reports "Collecting data" and shows "Chance to be best" and "Lift vs control" as "—".
We did not find out why (control has zero conversions; we have not tested whether that is the reason). The sample ratio
check is not shown on this page, so we have no value to report for it; the 197 / 203 split is the only evidence of the
arm balance, and it is the local count above. The experiment is still **Running** in Flagsmith, at 50% / 50%.

The pre-registered decision rule needs the dashboard to show a 95% or higher chance that the fixed docs beat control on
`integration_passed`, plus the token check above. The dashboard cannot show that number, so the first condition **cannot
be evaluated as pre-registered** and the roll-out decision stays _open_. The result above rests on the local grader
counts, not on a dashboard probability.

**Pre-registration and deviations.** The hypothesis, design, decision rule and analysis plan are in
[EXPERIMENT.md](EXPERIMENT.md), and it also records every deviation (the token guardrail change D1; the laptop freeze and
resume D2; duplicate SDK events D3; three double exposures from retried runs D4).

| What | Commit | Time (IST, 2026-11-27) |
|---|---|---|
| Pre-registration (hypothesis, design, analysis plan) | `d84b442` | 13:40:19 |
| Code and prompts frozen for Production | `f6c9d00` | 12:08:41 |
| Deviation D1 (token guardrail) | `edacbca` | 16:22:55 |
| **Production run**, `run-0001`..`run-0400` | _no commit; first LLM request 16:23:42, last 17:30:31_ | 16:23:42 to 17:30:31 (30 min 59 s freeze gap, D2) |
| Production results (chart and summary) | `97302f8` | 17:31:10 |
| Execution deviations D2 to D4 | `724495b` (times corrected in `e053c16`) | 17:33:48 |

## The problem: silent data loss

Flagsmith's Python docs tell you how to keep events from being dropped in a short-lived script:

> In short-lived scripts and jobs, pass `max_buffer_items=1` to `EventProcessorConfig` so each event is sent as it is
> tracked.
> (`docs/docs/experimentation/run-an-experiment.mdx`, lines 209-210; the agent prompt repeats it at line 111 of
> `set-up-with-a-coding-agent.mdx`)

With that setting, tracking an event right after the exposure can evict the exposure from the buffer before the sender
thread has taken it. The script exits 0, the SDK logs one warning line, and the conversion arrives without its exposure,
so the user is never enrolled in the experiment. Nothing fails loudly.

- In our manual reproduction the exposure was dropped in **13 of 13** back-to-back runs, and in 0 of 3 when a 2-second
  pause separated the two calls (so it is a race, not a constant). Details: [FINDINGS.md](FINDINGS.md).
- Without `flush_events()` and `close()`, `max_buffer_items=1` does not even send the conversion before the process exits.
- AI agents do what the docs say. In Pilot 2, **40 of 40** generated programs used `max_buffer_items=1`, and **none**
  delivered both events.

## The experiment

> Does replacing that one docs note raise the share of AI-written integrations that deliver their events?

- **Primary metric `integration_passed`** (higher is better). **Guardrail `tokens_used`**: the fixed arm's mean must stay
  within 110% of control's. Flagsmith's experiment wizard allows one primary metric, so the guardrail is computed locally
  by `analyse.py` (deviation D1 in [EXPERIMENT.md](EXPERIMENT.md)).
- Run IDs `run-0001`..`run-0400`, split by Flagsmith, all in one model-quota day.

### How it works

```
  run ID (run-0001 ...)
        |  run_trials.py asks Flagsmith for the experiment flag `agent_prompt`
        v
  Flagsmith (self-hosted)  -- Pilot / Production environment, records the exposure
        |  variant: control | with_example (= docs fixed)
        v
  prompt = official step 7 + warnings  +  docs file for that variant  +  task.md  +  checkout.py
        |
        v  one call
  LLM (Gemini 3.5 Flash Lite via an OpenAI-compatible endpoint)  ->  a modified checkout.py
        |
        v
  grader.py runs it in a temp dir  --its events-->  Flagsmith SANDBOX environment  -->  Postgres events table
        |                                                                                      |
        +------------------ reads the table for exposure + purchase_completed <----------------+
        v
  PASS only if exit code 0 AND exposure AND purchase_completed
        |
        v
  run_trials.py records `integration_passed` (if PASS) and `tokens_used` back to Flagsmith (Pilot / Production)
        |
        v
  Flagsmith Experimentation dashboard: chance to beat control, credible interval, sample ratio check
```

Two Flagsmith environments play two different roles:
- **Sandbox** is the task: the AI's code sends its events here, and the grader checks them in the events table.
- **Pilot / Production** is the experiment: `run_trials.py` records each run's exposure, `integration_passed` and
  `tokens_used` there, and Flagsmith's Experimentation dashboard reports the result.

**What is self-hosted:** Flagsmith itself (`docker-compose.yml`: API, task processor, Postgres with the events table
`public.experimentation_sdkexperimentationevent`, Postgres exposed on 5432 for the grader) and the grader. The only hosted
service is the LLM API.

## The four pilots: what we found, what we changed

Each pilot was 40 runs on the Pilot environment and is not part of the result.

1. **Pilot 1 (official prompt only, a code example in one arm):** control passed 0 of 25 (invented SDK imports), the example arm 15 of 15.
   **Changed:** control could not succeed without the docs the prompt points at, so both arms now get the Python docs, verbatim.
2. **Pilot 2 (docs given, example in one arm):** 0 of 40 passed; all 40 programs set `max_buffer_items=1` and 34 lost data.
   **Changed:** an example cannot override the docs, so the example was dropped and the docs note itself became the variable.
3. **Pilot 3 (docs note A/B):** control 0 of 24, fixed docs 8 of 16; all 15 crashes were an invented `Flag` attribute because the
   docs never show how to read a flag's value. **Changed:** one shared line in `task.md`: the button text is the flag's `.value`.
4. **Pilot 4 (final design):** control 0 of 27, fixed docs 13 of 13, no crashes, tokens +3.7%. **Changed:** nothing; the design was
   frozen for Production.

The grader was calibrated on 7 reference programs, each failing for its expected reason, and our own events were checked
against `results.csv` after every pilot.

## Limitations

- **One model:** Gemini 3.5 Flash Lite, which often invents SDK details. **Stronger models or full coding agents may not
  follow the docs' advice literally** (or may run their code and notice the missing events), so control could look better than here.
- **One task:** a tiny Python script on one SDK. A docs fix that works here may not carry over to other apps or languages.
- **Prompt plus a docs excerpt, no web access:** one prompt and one reply, with no tools and no ability to run its own
  code. We paste the Python docs sections in verbatim (apart from the one note); the model cannot open any page.
- **Versions:** self-hosted Flagsmith 2.295.2 and the Python SDK `flagsmith` 6.7.0. The behaviour may differ in other versions.
- **Large effect:** 0% against 100% measures one docs note, not docs quality in general, and the pilots predicted it.
- **The SDK problem is a race.** The fixed docs avoid it; they do not remove it.
- **Execution deviations:** a laptop freeze, duplicate SDK events on 9 runs and 3 double exposures from retried runs. They do
  not change `results.csv` or these numbers; details in [EXPERIMENT.md](EXPERIMENT.md), D2 to D4.

## Links

Placeholders, to be filled when they exist:
- Dashboard screenshot (Production experiment page): [`results/dashboard_production.png`](results/dashboard_production.png)
- SDK issue (`flagsmith-python-client`): [Flagsmith/flagsmith-python-client#292](https://github.com/Flagsmith/flagsmith-python-client/issues/292)
- Docs issue: [Flagsmith/flagsmith#9166](https://github.com/Flagsmith/flagsmith/issues/9166)
- Docs PR: [Flagsmith/flagsmith#9167](https://github.com/Flagsmith/flagsmith/pull/9167)
- Demo video: _TBD_

## How to reproduce

Requirements: Docker, Python 3.13 (we used 3.13.4), and an API key for an OpenAI-compatible or Anthropic model.

1. **Start Flagsmith:** `docker compose up -d`, then open http://localhost:8000, create an organisation and a project, and three
   environments: **Sandbox**, **Pilot**, **Production**. In each: Environment Settings -> Warehouse -> **Flagsmith database** ->
   Enable. (The compose file uses the `latest` image; we ran 2.295.2.)
2. **Sandbox:** create `checkout_button` as a multivariate flag with a running experiment and a `purchase_completed` metric,
   otherwise no exposures are recorded. **Pilot and Production:** create `agent_prompt` (value `control`, one variation with
   key `with_example`, 50/50), the metric `integration_passed` (occurrence, up) as the experiment's primary metric, and an
   experiment. Start the Production experiment only when you are ready: starting locks the flag.
3. **Install:** `pip install flagsmith==6.7.0 psycopg2-binary python-dotenv httpx matplotlib tzdata`
4. **Configure:** `cp .env.example .env` and fill it in (the three environment keys, `FLAGSMITH_ENV_KEY` = the Sandbox key,
   `PGPASSWORD=password`, `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`). `.env` is gitignored; never commit keys.
5. **Calibrate the grader:** `python calibrate.py 2` must classify all 7 reference programs correctly before any trial.
6. **Pilot:** `python run_trials.py --env pilot --prefix pilot4 --n 40`, then `python analyse.py --prefix pilot4-`. Check that the
   Pilot events table matches `results.csv` per run.
7. **Pre-register, then Production:** commit `EXPERIMENT.md` first, freeze the code and prompts, then
   `python run_trials.py --env production --n 400` and `python analyse.py --prefix run-`. Save the output as
   `results/summary.txt` and the chart `analysis_run.png` as `results/production_chart.png`.

`run_trials.py` is resumable (finished run IDs are skipped), rate-limited to 12 requests per minute, and stops cleanly at
450 requests per Pacific quota day. Use `--concurrency` to change the number of workers; it changes speed only.

## Repository layout

- `EXPERIMENT.md` pre-registration, deviations and pilot history; `FINDINGS.md` the SDK bug write-up; `PROJECT_SPEC.md` the spec.
- `results/` the Production chart and summary; `results.csv` (local, gitignored) holds the per-run rows.
- `sample_app/checkout.py` the task; `task.md` and `prompts/` what the model is asked (`prompts/with_example.md` is retired).
- `grader.py`, `calibrate.py`, `reference/` the grader and its good and bad reference programs.
- `run_trials.py` runs the trials; `analyse.py` summarises and charts them; `docker-compose.yml` self-hosted Flagsmith.
- The events table is `public.experimentation_sdkexperimentationevent` (not `flagsmith_exp.events`).
