import hashlib


def make_idempotency_key(ticket_id: int, action: str) -> str:
    digest = hashlib.sha256(f"{ticket_id}:{action}".encode("utf-8")).hexdigest()[:20]
    return f"ticket-{ticket_id}-{digest}"
