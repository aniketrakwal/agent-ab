"""Tiny checkout demo: show the button text for a user, simulate a purchase, exit."""
import sys

BUTTON_TEXT = "Buy now"


def get_button_text(user_id: str) -> str:
    return BUTTON_TEXT


def simulate_purchase(user_id: str) -> None:
    print(f"{user_id} completed a purchase")


def main() -> None:
    user_id = sys.argv[1] if len(sys.argv) > 1 else "anonymous"
    print(f"[{user_id}] Checkout button: {get_button_text(user_id)}")
    simulate_purchase(user_id)


if __name__ == "__main__":
    main()
