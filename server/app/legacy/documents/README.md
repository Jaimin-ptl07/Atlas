# Legacy document pipeline (frozen)

The M4 PDF upload and OCR pipeline, from before Atlas became an action integrity
platform. Frozen by [ADR-0012](../../../../docs/adr/0012-freeze-m4-document-pipeline.md):
no new features, and no imports from new code. ADRs 0001-0004 apply only here.

- API: `/documents`, `/jobs/{id}` (paths unchanged)
- Worker: `python -m app.legacy.documents.worker`
- Tables: `documents`, `jobs`
- Needs Redis, SeaweedFS and, for real OCR, Azure Document Intelligence

## Do not copy the claim logic

`JobRepository.finish` and `retry` check only that the job is `running`, not which
attempt holds it. If worker A's lease expires and worker B reclaims the job, A can
still overwrite B's run. Action attempts need a fencing token (CLAUDE.md,
invariant 10).

Expired leases also go straight back to the queue. That is safe for repeatable
OCR, but never for actions: a possibly dispatched action becomes `OUTCOME_UNKNOWN`.

## Vocabulary

- **Document**: an uploaded PDF with its derived text and processing status.
- **Job**: a durable unit of work moving a Document through one Processing Stage.
- **Processing Stage**: a named transformation; OCR is the only one.
- **Job Status**: queued, running, completed, failed.
- **Document Status**: processing, ready, failed.

A Job is not an Action or an Attempt.
