# agent-ab: an A/B test where each "user" is one AI coding run

We use Flagsmith Experimentation to test whether a docs fix changes how often AI-written code delivers Flagsmith
events correctly. Details and results: `EXPERIMENT.md`. Bug write-up: `FINDINGS.md`. Full spec: `PROJECT_SPEC.md`.

## Variant mapping (important)

The experiment flag is `agent_prompt`. Its variation keys are locked, so the key `with_example` was kept even though
the design changed. **Today it means "docs fixed".**

| Variation key | Arm | Docs file in the prompt |
|---|---|---|
| `control` | docs as published | `prompts/docs_python.md` (recommends `max_buffer_items=1`) |
| `with_example` | docs fixed | `prompts/docs_python_fixed.md` (default buffer, `flush_events()` then `close()`) |

Both arms get the same prompt otherwise: `prompts/control.md` (official step 7 + warnings) + docs file + `task.md` +
`sample_app/checkout.py`. `prompts/with_example.md` is the retired 29-line-example prompt from Pilot 1 and 2 and is
not used any more.

## Layout
- `sample_app/checkout.py`: the task the AI is given.
- `task.md`, `prompts/`: what the AI is asked.
- `grader.py`: runs the generated code in a temp dir against the Sandbox environment and checks the events table.
- `calibrate.py`, `reference/`: good and bad reference solutions the grader must classify correctly.
- `run_trials.py`: gets the variant from Flagsmith, calls the LLM, grades, records `integration_passed` and
  `tokens_used`, appends to `results.csv`.
- `docker-compose.yml`: self-hosted Flagsmith (Postgres exposed on 5432 so the grader can read the events table).

## Setup
1. `docker compose up -d`, then create the environments and flags in the Flagsmith UI (see `PROJECT_SPEC.md`).
2. `cp .env.example .env` and fill it in. `.env` is gitignored; never commit keys.
3. `python calibrate.py 2` must pass before any trial.
4. `python run_trials.py --env pilot --prefix pilot3 --n 40`

Events table: `public.experimentation_sdkexperimentationevent` (not `flagsmith_exp.events`).
