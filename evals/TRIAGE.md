# Fake eval mismatch triage

The eight mismatches in the prior 68% scorecard were inspected against the policy documents and rerun through the real graph. Most were caused by the harness combining tickets with unrelated seeded order evidence: the ticket email belonged to customer 1 while orders were assigned to other customers, and order tracking/fulfillment states did not match the stated scenario.

| Scenario | Prior expected vs actual | Category | Root cause and disposition |
|---|---|---|---|
| `return_1` | refund/refund vs escalate/escalate | Wrong expectation vs policy docs | The scenario supplied no unused-item or original-packaging evidence. ESC-4 requires escalation for missing required evidence and RET-2 defines the missing return-condition facts. Updated expected outcome to escalate/none. |
| `damaged_1` | replace/replace vs escalate/escalate | Harness bug | Ticket/order emails mismatched in shared seed data. The harness now aligns them and creates a recent delivered event. The policy node also now derives delivery age for `delivered`, fixing a real engine gap. Final: replace/replace (DAM-2). |
| `wrong_item_1` | replace/replace vs escalate/escalate | Harness bug | Same synthetic identity mismatch and unrelated tracking state. Scenario-specific delivered evidence now reaches DAM-4. Final: replace/replace. |
| `cancel_before_fulfillment_1` | cancel/cancel vs escalate/escalate | Harness bug | Seeded order was fulfilled/tracked despite the scenario being pre-fulfillment. The fixture now uses unfulfilled state. CAN-1 selects cancel; the graph correctly pauses for approval, so expected action is `approval_required`. Final: cancel/approval_required. |
| `address_change_1` | update_address/update_address vs escalate/escalate | Harness bug | Seeded identity and shipment state were unrelated to the scenario. The fixture now uses the ticket identity and unfulfilled order. CAN-4 selects the address update, gated on approval. Final: update_address/approval_required. |
| `wismo_lost_2` | refund/refund vs escalate/escalate | Harness bug | Shared seed gave this scenario a different customer identity and stuck tracking. The harness now supplies a lost shipment for the scenario. Final: refund/refund (SHIP-3). |
| `damaged_2` | replace/replace vs escalate/escalate | Harness bug | Shared seed identity/tracking did not describe the reported damage. Scenario now has matching identity and a recent delivered event; delivery-age mapping is covered by regression test. Final: replace/replace (DAM-2). |
| `address_change_2` | update_address/update_address vs escalate/escalate | Harness bug | Shared seed identity and fulfillment state did not fit the request. The harness now gives a matching identity and unfulfilled order. CAN-4 applies and pauses for approval. Final: update_address/approval_required. |

No FakeLLM classification script was the cause. The return expectation change is justified by ESC-4 and RET-2; CAN-1 and CAN-4 justify the proposed resolutions, while the action metric now records the actual approval handoff instead of claiming an unapproved write occurred.

Additional expectation correction outside those eight: `return_2` had appeared to match refund because its shared seed order happened to be marked lost, invoking SHIP-3. Once the fixture represents the delivered return request, the order has no unused/original-packaging evidence; the expected result is therefore escalate/none under ESC-4 and RET-2. This removes a false match caused by unrelated seed data.
