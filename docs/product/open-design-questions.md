# Open design questions

Gaps found while reviewing the blueprint. Decide these in week 2, before the
state machine is implemented, then update blueprint section 9 and delete the entry.
Recommendations are proposals, not decisions.

| # | Gap | Recommendation |
|---|---|---|
| 1 | No transition covers an approval that expires. | Return to `AWAITING_APPROVAL` with a new approval request, so the operation key stays usable. |
| 2 | `AUTHORIZED` has no exit if the recheck before a claim fails. | Add `AUTHORIZED -> DENIED` and `AUTHORIZED -> AWAITING_APPROVAL`. |
| 3 | A policy can change while an action awaits approval. | Re-evaluate at decision time and again at claim; add `AWAITING_APPROVAL -> DENIED`. |
| 4 | `NOT_APPLIED` leads only to `AUTHORIZED`, though current policy may require approval or deny. | Add `NOT_APPLIED -> AWAITING_APPROVAL` and `NOT_APPLIED -> DENIED`. |
| 5 | Nothing says who acts when an `EXECUTING` lease expires because the customer process died. | The Atlas worker moves it to `OUTCOME_UNKNOWN`, never back to `AUTHORIZED`. |
| 6 | A valid receipt can arrive late, from a stale attempt or a customer outbox. The FDI crash test needs this. | Store it as evidence and let reconciliation use it. Never let the stale attempt write action state directly. |
| 7 | `FAILED` and `NOT_APPLIED` can both mean "did not happen", but only one allows a retry. | `FAILED` is terminal and non-retriable; a retriable known non-application is `NOT_APPLIED`. Add `EXECUTING -> NOT_APPLIED`. |
| 8 | An inconclusive lookup can only go to `MANUAL_REVIEW`, even if the provider is just lagging. | Allow `RECONCILING -> OUTCOME_UNKNOWN` with a bounded number of scheduled lookups. |
| 9 | Python cannot skip an `async with` body, so the SDK example does not show what happens when the action already succeeded, is pending, or is denied. | Raise typed exceptions on entry, or take the handler as a callable. Decide before week 4. |
| 10 | Reviewer permissions are needed in week 6, but roles are scheduled for week 11. | Bring a minimal role model into week 6. |
