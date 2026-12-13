# Refund policy
- **REF-1**: Refunds may be issued only after the order and customer identity are verified.
- **REF-2**: Automatic refund approval is capped at $100 per order.
- **REF-3**: An order already marked refunded must not receive another refund.
- **REF-4**: Customers with 3 or more prior refunds require escalation before another refund.
- **REF-5**: A refund request for a delivered order within 30 days of delivery may be approved up to the $100 automatic cap only after the return is recorded as received (REF-8).
- **REF-6**: A refund request more than 30 days after delivery is outside the standard return and refund window and must be declined with an explanation.
- **REF-7**: Partial refunds require a human to confirm the amount; the current mock adapter only supports full-order refunds.
- **REF-8**: A refund for a delivered order may be issued only after the return is recorded as received. If return receipt is false, explain the next step; if it is unknown, escalate for verification. Never infer receipt from a refund request or from the customer's statement alone.
