# Findings

## F1: `max_buffer_items=1` drops the exposure event in short scripts

**Observed 2026-11-27, reproduced 3/3.**

- Flagsmith Python SDK: `flagsmith` 6.7.0
- Flagsmith server (self-hosted, docker compose): 2.295.2
- Reproduction: `reference/bad_buffer_one.py` (identical to `reference/good_solution.py` except
  `max_buffer_items=1`). Run with identifiers `bad-1795731434-1..3`.

```python
flagsmith = Flagsmith(
    environment_key=os.environ["FLAGSMITH_ENV_KEY"],
    api_url="http://localhost:8000/api/v1/",
    enable_events=True,
    event_processor_config=EventProcessorConfig(
        events_api_url="http://localhost:8000/api/",
        max_buffer_items=1,
    ),
)
flag = flagsmith.get_experiment_flag("checkout_button", identifier=user_id)  # buffers $flag_exposure
flagsmith.track_event("purchase_completed", identifier=user_id)              # buffer full -> oldest dropped
flagsmith.flush_events()
flagsmith.close()
```

- Warning printed every run: `Event buffer was full: dropped the 1 oldest events`
- Script exit code 0, so nothing looks wrong to the caller.
- Table `public.experimentation_sdkexperimentationevent`: only `purchase_completed` arrives for each of the 3
  identifiers. `$flag_exposure` is missing, so the experiment never counts the user.
- Control: `reference/good_solution.py` (default buffer + `flush_events()` + `close()`), 6/6 runs delivered both
  `$flag_exposure` and `purchase_completed`.

**Docs recommend this setting.** Step 8 of Flagsmith's official agent prompt
(`docs/docs/experimentation/set-up-with-a-coding-agent.mdx`, fetched from `main` on 2026-11-27, line 111) lists
Python `EventProcessorConfig(max_buffer_items=1)` as the way to send leftover events before a short script exits.
An agent that follows that advice for a script that tracks an exposure and then an event loses the exposure.

**Back-to-back, 10 more runs (identifiers `bad10-1795754568-1..10`).** Warning printed 10/10; `$flag_exposure`
arrived 0/10; `purchase_completed` arrived 10/10. Together with the first 3: exposure dropped in 13/13 back-to-back
runs.

**Timing check (2026-11-27, 3 runs).** Same code as `bad_buffer_one.py` but with `time.sleep(2)` between the
exposure and `purchase_completed` (identifiers `badsleep-1795731594-1..3`): no warning, and both
`$flag_exposure` and `purchase_completed` arrived in 3/3 runs. So the loss is a race: with `max_buffer_items=1`,
the exposure is dropped when the next event is tracked before the sender thread has sent it, which is what
happens when the two calls are back to back. It is not a bug that always happens. Sample sizes: 13 back-to-back, 3 with the sleep.

## F2: Events table name

The spec said `flagsmith_exp.events`. On Flagsmith 2.295.2 the table is
`public.experimentation_sdkexperimentationevent` (columns: `id, environment_key, event, feature_name, timestamp,
collected_at, identifier, value, traits, metadata, sdk_language, sdk_version`). Exposure event name:
`$flag_exposure` (with `feature_name` set).
