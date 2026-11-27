Run an A/B test on the checkout button text with Flagsmith Experimentation. Flag: `checkout_button`.
Conversion event: `purchase_completed`. The Flagsmith instance is self-hosted at {api_url}, events URL {events_url},
environment key in env var `FLAGSMITH_ENV_KEY`. The user ID is the `user_id` argument. Return the complete
modified `checkout.py` only. The button text is the flag's `.value`.

You are running non-interactively: treat your plan as confirmed and output the final code.
