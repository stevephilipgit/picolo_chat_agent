import re
from dataclasses import dataclass

from decimal import Decimal, InvalidOperation

RULE_ID_PATTERN = re.compile(r"\b[A-Z]{2,4}-\d+\b")
RISK_FLAG_TERMS = {
    "fraud", "high_value", "identity_mismatch", "repeat_refund_history",
    "already_refunded", "delivery_dispute", "address_confirmation_required",
    "incomplete_or_conflicting_evidence", "incomplete_order_evidence",
    "repeat_contact", "unclassified_request", "incomplete_return_evidence",
    "wrong_item", "DAM-3"
}
INTERNAL_NOTE_PATTERNS = [
    r"\binternal\s+noted\b",     # "internal noted" as a phrase
    r"\binternal\b",             # "internal" standalone
    r"\bconfidential\b",         # "confidential" standalone
]

URL_PATTERN = re.compile(r"\b(?:https?://|www\.)\S+", re.I)
EMAIL_PATTERN = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
AMOUNT_PATTERN = re.compile(r"(?<!\w)(?:\$|USD\s*)(\d[\d,]*(?:\.\d{1,2})?)(?!\w)", re.I)
TIMELINE_PATTERN = re.compile(
    r"\b(?:within|in)\s+\d+\s+(?:minutes?|hours?|business\s+days?|days?|weeks?)\b|"
    r"\b(?:by|before)\s+(?:tomorrow|the end of the day|\d{1,2}/\d{1,2})\b", re.I,
)
ACTION_CLAIM_PATTERNS = {
    "refund": re.compile(r"\b(?:refund (?:has been|was) issued|issued (?:your|a) refund|refunded you|processed your refund)\b", re.I),
    "replace": re.compile(r"\b(?:replacement (?:has been|was) (?:created|ordered|sent)|sent (?:you )?a replacement)\b", re.I),
    "reship": re.compile(r"\b(?:reshipped|reshipment (?:has been|was) created)\b", re.I),
    "cancel": re.compile(r"\b(?:order (?:has been|was) cancelled|cancelled your order)\b", re.I),
    "update_address": re.compile(r"\b(?:address (?:has been|was) updated|updated your shipping address)\b", re.I),
}
SNAKE_CASE_PATTERN = re.compile(r"\b[a-z]+_[a-z0-9_]+\b")


@dataclass(frozen=True)
class LintContext:
    order_total_cents: int | None = None
    action_taken: str | None = None
    customer_email: str | None = None


def lint_reply(draft: str, context: LintContext | None = None) -> tuple[bool, list[str], list[str]]:
    """Reject ungrounded amounts, timelines, links, identities and action claims."""
    context = context or LintContext()
    passed, issues, rule_ids = lint_reply_draft(draft)
    issues = list(issues)
    if URL_PATTERN.search(draft):
        issues.append("Links are not supported in customer replies")
    for match in EMAIL_PATTERN.finditer(draft):
        if not context.customer_email or match.group(0).casefold() != context.customer_email.casefold():
            issues.append("Unverified email address in reply")
            break
    allowed_amount: Decimal | None = None
    if context.order_total_cents is not None:
        allowed_amount = (Decimal(context.order_total_cents) / Decimal(100)).quantize(Decimal("0.01"))
    for match in AMOUNT_PATTERN.finditer(draft):
        try:
            stated = Decimal(match.group(1).replace(",", "")).quantize(Decimal("0.01"))
        except InvalidOperation:
            issues.append("Invalid monetary amount in reply")
            continue
        if allowed_amount is None or stated != allowed_amount:
            issues.append("Unverified monetary amount in reply")
            break
    if TIMELINE_PATTERN.search(draft):
        issues.append("Unverified time promise in reply")
    for action, pattern in ACTION_CLAIM_PATTERNS.items():
        if pattern.search(draft) and context.action_taken != action:
            issues.append("Reply claims an action that was not completed")
            break
    if SNAKE_CASE_PATTERN.search(draft):
        issues.append("Internal identifier in reply")
    return not issues and passed, issues, rule_ids


def lint_reply_draft(draft: str) -> tuple[bool, list[str], list[str]]:
    """Lint a reply draft for internal information leaks.

    Returns (passed, issues, rule_ids) where:
    - passed: True if no issues found
    - issues: list of human-readable issue descriptions
    - rule_ids: list of rule IDs found in the draft
    """
    issues: list[str] = []
    found_rule_ids = list(set(RULE_ID_PATTERN.findall(draft)))
    if found_rule_ids:
        issues.append(f"Rule IDs found: {', '.join(found_rule_ids)}")
    lower = draft.lower()
    found_risks = [term for term in RISK_FLAG_TERMS if term in lower]
    if found_risks:
        issues.append(f"Risk flags found: {', '.join(set(found_risks))}")
    for pattern in INTERNAL_NOTE_PATTERNS:
        if re.search(pattern, lower):
            issues.append("Internal note pattern detected")
    passed = len(issues) == 0
    return (passed, issues, found_rule_ids)
