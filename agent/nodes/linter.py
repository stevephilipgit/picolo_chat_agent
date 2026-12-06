import re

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