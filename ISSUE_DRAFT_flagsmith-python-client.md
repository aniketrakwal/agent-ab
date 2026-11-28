<!-- DRAFT. NOT POSTED. Target repo: github.com/Flagsmith/flagsmith-python-client. The docs lines quoted below live in
     github.com/Flagsmith/flagsmith (docs/docs/experimentation/), so a linked second issue or PR there may be needed. -->

# `max_buffer_items=1` drops the exposure event when the next event is tracked right after it (and the docs recommend this setting for short scripts)

## Summary
With `EventProcessorConfig(max_buffer_items=1)`, calling `track_event()` immediately after `get_experiment_flag()`
drops the `$flag_exposure` event. The script exits 0, the SDK logs one warning, and the conversion event arrives
without its exposure, so the identity is never enrolled in the experiment. The Flagsmith docs recommend exactly this
setting for short-lived scripts.

## Versions
- `flagsmith` (Python SDK) 6.7.0, Python 3.13.4, Windows 11
- Flagsmith server 2.295.2, self-hosted with the project's `docker-compose.yml`, "Flagsmith database" warehouse
- API URL `http://localhost:8000/api/v1/`, events URL `http://localhost:8000/api/`

## Reproduction
`checkout_button` is a multivariate flag with a running experiment in the environment.

```python
import os, sys
from flagsmith import Flagsmith, EventProcessorConfig

flagsmith = Flagsmith(
    environment_key=os.environ["FLAGSMITH_ENV_KEY"],
    api_url="http://localhost:8000/api/v1/",
    enable_events=True,
    event_processor_config=EventProcessorConfig(
        events_api_url="http://localhost:8000/api/",
        max_buffer_items=1,
    ),
)

user_id = sys.argv[1]
try:
    flag = flagsmith.get_experiment_flag("checkout_button", identifier=user_id)   # buffers $flag_exposure
    flagsmith.track_event("purchase_completed", identifier=user_id)               # evicts it
finally:
    flagsmith.flush_events()
    flagsmith.close()
```

Run with a fresh identifier each time and look in the events table
(`public.experimentation_sdkexperimentationevent`).

## Actual
Every run prints `Event buffer was full: dropped the 1 oldest events`, exits 0, and only `purchase_completed` is in
the table. No `$flag_exposure` row.

- Back to back, as above: **13 of 13 runs** lost the exposure (3 + 10 runs, fresh identifiers each).
- Same code with `time.sleep(2)` between the two calls: 0 of 3 runs lost it. It looks like a race with the sender
  thread, not a deterministic loss.
- Same code with the default buffer (no `max_buffer_items`): 6 of 6 runs delivered both events.
- Without `flush_events()`/`close()` and with `max_buffer_items=1`, no events arrive at all (3 of 3 manual runs): the
  setting does not send "as it is tracked" before the process exits.

## Expected
Either the exposure is not dropped, or the documented setting for short scripts is not one that loses it.

## Where it comes from (from reading `flagsmith/analytics.py` 6.7.0, not verified in a debugger)
`_buffer_event` appends the event, then calls `_drop_oldest_events()`, and only then notifies the sender thread
once the buffer holds a full buffer of new events. With a maximum of 1, a second event tracked before the sender thread
has taken the first one evicts it.

## Docs that recommend the setting
Fetched from `main` on 2026-11-27.
- `docs/docs/experimentation/run-an-experiment.mdx`, lines 209-210 (Python tab, "Initialise"): "Events still buffered
  when the interpreter exits are dropped. In short-lived scripts and jobs, pass `max_buffer_items=1` to
  `EventProcessorConfig` so each event is sent as it is tracked."
- `docs/docs/experimentation/set-up-with-a-coding-agent.mdx`, line 111 (step 8 of the agent prompt): lists Python
  `EventProcessorConfig(max_buffer_items=1)` as how to send what is left before the script exits.

## Real-world impact
We ran a small experiment where each "user" is one AI-generated Python script built from the docs above (model
Gemini 3.5 Flash Lite, 40 runs, Pilot environment, grader checks the events table):
- **40 of 40** generated programs set `max_buffer_items=1`, because the docs say to.
- **34 of 40** lost data: 18 sent no events at all (no flush or close), 16 lost only the exposure, including all 15
  runs that also called `flush_events()` and `close()`. The other 6 crashed for unrelated reasons.
- **0 of 40** delivered both events.

A script that follows the documented advice gets an experiment that records conversions but no exposures.

## Suggestions
1. Docs: recommend the default buffer plus `flush_events()` then `close()` before exit for short scripts, and say not
   to rely on `max_buffer_items=1`.
2. SDK: avoid evicting an event the sender thread is about to send (or make eviction wait for the in-flight send), and
   consider a warning that names the dropped event type, since a dropped `$flag_exposure` silently corrupts results.

Happy to share the scripts and the raw per-run data.
