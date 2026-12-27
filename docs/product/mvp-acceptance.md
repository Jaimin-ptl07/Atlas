# MVP acceptance

The matrix of [the blueprint](ATLAS_PRODUCT_AND_ENGINEERING_BLUEPRINT.md), section 35, and a
test for each row. CI runs all of them against real PostgreSQL. Paths start at `server/tests`
unless they say otherwise.

| Scenario | Test |
|---|---|
| First request, same key and same input | `integration/test_actions_api.py`: `test_concurrent_identical_registrations_create_one_action` |
| Same key, changed input | `integration/test_actions_api.py`: `test_concurrent_different_registrations_have_one_winner` |
| Concurrent claims | `concurrency/test_many_callers.py`: `test_claims_for_one_action` |
| Policy denial | `packages/python-sdk/tests/test_models.py`: `test_every_other_state_raises`; `integration/test_attempts_api.py`: `test_only_authorized_actions_can_be_claimed` |
| Approval required | `integration/test_authorization_api.py`: `test_approve_then_run_once` |
| Approval input changes | `integration/test_authorization_api.py`: `test_changed_input_does_not_inherit_an_approval` |
| Approval expires | `integration/test_authorization_api.py`: `test_expired_approval_cannot_authorize_a_claim` |
| Provider commits, then times out | `packages/python-sdk/tests/test_contract.py`: `test_commit_then_timeout_is_unknown_and_not_retried` |
| Provider confirms applied | `examples/customer-support-agent/tests/test_scenarios.py`: `test_approved_refund_whose_answer_is_lost` |
| Provider confirms absence | `integration/test_reconciliation_api.py`: `test_proven_absence_allows_a_new_attempt` |
| Provider cannot establish the result | `integration/test_reconciliation_api.py`: `test_absence_too_early_or_never_proven_settles_nothing` |
| Worker restart | `fault_injection/test_crashes.py`: `test_worker_dies_while_it_sends_an_event` |
| Duplicate event delivery | The same test: the receiver gets the event twice, with one `id` to recognise it by |
| Stale worker finalization | `integration/test_attempts_api.py`: `test_late_report_of_an_older_attempt_does_not_settle_the_newer_one` |
| Unauthorized tenant query | `integration/test_actions_api.py`: `test_other_projects_cannot_see_an_action`; `integration/test_authorization_api.py`: `test_other_tenants_see_nothing` |
| Manual resolution | `integration/test_reconciliation_api.py`: `test_operator_resolves_with_evidence`, `test_only_operators_resolve` |
| Customer process restart | `examples/financial-correction/test_correction.py`: `test_crash_between_the_commit_and_the_report` |

## Not accepted yet

- **The FDI pilot is built, but nobody uses it yet.** In
  [FDI's pull request 172](https://github.com/Jaimin-ptl07/FinancialDocumentIntelligence/pull/172),
  a correction of an extracted value runs as `financial_field.update`. On 27 December 2026 its
  scenarios passed against a real Atlas server and worker on a developer's machine: approval,
  refusal, a lost outcome, and FDI killed between its commit and its report. The pull request is
  not merged, and no analyst has worked with it.
- **Someone else following the quickstart.** So far only its author has.
