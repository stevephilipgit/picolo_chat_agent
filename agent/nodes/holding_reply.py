"""Deterministic, empathetic customer messages for hand-offs to a human.

Used for every escalation instead of a one-size-fits-all sentence. It acknowledges
repeated contact (the brief's sample ticket) without promising any outcome or time.
"""
from __future__ import annotations

_ORDINALS = {2: "second", 3: "third", 4: "fourth", 5: "fifth"}


def _first_name(email: str | None, name: str | None) -> str | None:
    if name and name.strip():
        return name.strip().split()[0].title()
    return None


def build_holding_reply(prior_contacts: int = 0, name: str | None = None,
                        topic: str | None = None) -> str:
    greeting = f"Hi {_first_name(None, name)}," if _first_name(None, name) else "Hi,"
    subject = f" about {topic}" if topic else ""
    if prior_contacts >= 2:
        nth = _ORDINALS.get(prior_contacts + 1, f"{prior_contacts + 1}th")
        opening = (f"I'm really sorry - I can see this is the {nth} time you've reached out{subject} "
                   "and you still don't have an answer. That is not the experience we want you to have.")
    elif prior_contacts == 1:
        opening = (f"Thank you for following up{subject}, and I'm sorry you've had to ask again.")
    else:
        opening = f"Thank you for getting in touch{subject}."
    return (f"{greeting} {opening} I've passed your case, with everything we know so far, to a "
            "member of our support team who will review it personally and reply to you directly. "
            "You don't need to send anything again.")
