<!-- Source: github.com/Flagsmith/flagsmith, docs/docs/experimentation/run-an-experiment.mdx (main, fetched 2026-11-27).
     Python content only, copied verbatim, in this order (source line numbers):
       Install or upgrade: heading 75, code 94-96
       Initialise: heading 133, code + note 195-210 (includes the max_buffer_items note)
       Record exposures: heading 304, text 306-307, get experiment flag 340-343,
         text 392-395, record exposure manually 421-429
       Track conversions: heading 507, text 509, code 535-538
     Tab wrappers and the other languages are left out.
     MODIFIED (docs_python_fixed.md): the max_buffer_items=1 note (source 209-210) is replaced by the note below; first
     sentence kept. Everything else is identical to docs_python.md. -->

### Install or upgrade

```bash
pip install "flagsmith>=6.3.0"
```

### Initialise

```python
from flagsmith import EventProcessorConfig, Flagsmith

flagsmith = Flagsmith(
    environment_key="YOUR_ENVIRONMENT_KEY",
    enable_events=True,
    # Self-hosted only:
    # api_url="https://flagsmith.example.com/api/v1/",
    # event_processor_config=EventProcessorConfig(
    #     events_api_url="https://events.flagsmith.example.com/",
    # ),
)
```

Events still buffered when the interpreter exits are dropped. In short-lived scripts and jobs, use the default buffer and
call `flush_events()` then `close()` before the script exits. Don't set `max_buffer_items=1`, because events tracked back
to back can be dropped.

### Record exposures

An exposure is the moment an identity is served a variation; it is what enrols them in the results. Getting the
experiment flag evaluates it and records the exposure in one call.

```python
# flagsmith: the client from Initialise
flag = flagsmith.get_experiment_flag("checkout_button", identifier="user_42")
```

The experiment flag call records the exposure as soon as it evaluates the flag, so use it where the user actually
experiences the change. If you evaluate in one place and display in another, don't use it. Evaluate with the SDK's
normal flag call instead, which records nothing, then record the exposure yourself at the point of display. Only record
it for identities enrolled in the experiment:

```python
# flagsmith: the client from Initialise
# Evaluate without recording an exposure
flag = flagsmith.get_identity_flags("user_42").get_flag("checkout_button")

# ...later, at the point of display
if flag.experiment and flag.experiment.in_experiment:
    flagsmith.track_exposure_event("checkout_button", identifier="user_42", value=flag.variant)
```

### Track conversions

Send a named event, optionally with a numeric value, traits and metadata. The name must match your metric's event name.

```python
# flagsmith: the client from Initialise
flagsmith.track_event("purchase", identifier="user_42", value=99.5)
```
