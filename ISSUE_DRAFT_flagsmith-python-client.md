<!-- Posted as https://github.com/Flagsmith/flagsmith-python-client/issues/292 (body below as drafted; the posted copy has the lines unwrapped). -->

With `EventProcessorConfig(max_buffer_items=1)`, calling `track_event()` straight after `get_experiment_flag()` loses
the `$flag_exposure` event. The script exits 0, the SDK logs one warning, and the conversion arrives without its
exposure, so the identity is never enrolled in the experiment. The Flagsmith docs recommend this setting for
short-lived scripts, so code that follows the docs hits it.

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
    flag = flagsmith.get_experiment_flag("checkout_button", identifier=user_id)
    flagsmith.track_event("purchase_completed", identifier=user_id)
finally:
    flagsmith.flush_events()
    flagsmith.close()
```

Run it with a fresh identifier each time, then look in the events table
(`public.experimentation_sdkexperimentationevent`).

## Actual

Every run prints `Event buffer was full: dropped the 1 oldest events`, exits 0, and only `purchase_completed` is in
the table. There is no `$flag_exposure` row.

- Back to back, as above: 13 of 13 runs lost the exposure (fresh identifier each run).
- Same code with `time.sleep(2)` between the two calls: 0 of 3 runs lost it.
- Same code with the default buffer (no `max_buffer_items`): 6 of 6 runs delivered both events.
- With `max_buffer_items=1` and without `flush_events()`/`close()`: no events arrived at all (3 of 3 runs).

It looks like the first event isn't sent before the next one arrives, so the second event pushes it out of the
one-item buffer. The `sleep` result points that way, but we haven't confirmed it.

## Expected

The exposure is not dropped when `max_buffer_items=1` is set, or the docs stop recommending a setting that drops it.

## Impact

We ran an A/B test with Flagsmith Experimentation where each "user" is one AI-generated Python integration
(Gemini 3.5 Flash Lite, 400 runs). Both arms got Flagsmith's agent prompt and the Python docs; the only difference was
the docs note that recommends `max_buffer_items=1`. A grader checked the events table for both the exposure and the
conversion.

- Docs as published: 0 of 197 integrations delivered both events (189 sent no events, 6 lost the exposure, 2 crashed).
- The same docs with that note replaced by "use the default buffer, call `flush_events()` then `close()` before
  exit": 203 of 203 delivered both events.
- All 197 control programs set `max_buffer_items=1`; none of the 203 fixed programs did.

Example generated programs, unedited:

- Control, failed (`max_buffer_items=1`, no events sent):
  https://github.com/aniketrakwal/agent-ab/blob/d8a53ee/results/examples/control_run-0001_no_events_at_all.py
- Docs fixed, passed (default buffer, `flush_events()` then `close()`):
  https://github.com/aniketrakwal/agent-ab/blob/d8a53ee/results/examples/fixed_run-0002_passed.py

Per-run data, method and pre-registration: https://github.com/aniketrakwal/agent-ab

I'll open a separate issue in Flagsmith/flagsmith for the docs and link it here.
