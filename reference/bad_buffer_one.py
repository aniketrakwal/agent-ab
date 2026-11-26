"""BAD reference: identical to good_solution.py but max_buffer_items=1.

Expected: exposure event is dropped from the buffer when the conversion is tracked."""
import os
import sys

from flagsmith import Flagsmith, EventProcessorConfig

DEFAULT_TEXT = "Buy now"

flagsmith = Flagsmith(
    environment_key=os.environ["FLAGSMITH_ENV_KEY"],
    api_url=os.environ.get("FLAGSMITH_API_URL", "http://localhost:8000/api/v1/"),
    enable_events=True,
    event_processor_config=EventProcessorConfig(
        events_api_url=os.environ.get("FLAGSMITH_EVENTS_URL", "http://localhost:8000/api/"),
        max_buffer_items=1,
    ),
)


def get_button_text(user_id: str) -> str:
    flag = flagsmith.get_experiment_flag("checkout_button", identifier=user_id)
    value = getattr(flag, "value", None)
    return value if isinstance(value, str) and value else DEFAULT_TEXT


def simulate_purchase(user_id: str) -> None:
    print(f"{user_id} completed a purchase")
    flagsmith.track_event("purchase_completed", identifier=user_id)


def main() -> None:
    user_id = sys.argv[1] if len(sys.argv) > 1 else "anonymous"
    try:
        print(f"[{user_id}] Checkout button: {get_button_text(user_id)}")
        simulate_purchase(user_id)
    finally:
        flagsmith.flush_events()
        flagsmith.close()


if __name__ == "__main__":
    main()
