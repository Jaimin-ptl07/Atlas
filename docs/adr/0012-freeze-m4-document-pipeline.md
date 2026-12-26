# Freeze the M4 document pipeline as legacy

The document and OCR pipeline is not part of the action platform (ADR-0005). We moved it to `server/app/legacy/documents` and froze it rather than deleting it now, because its tests cover the shared database code and its queue and concurrency patterns are useful references.

## Consequences

- No new features, and new code cannot import it (enforced by the architecture test).
- Routes and tables are unchanged, so no migration is needed. The worker command is now `python -m app.legacy.documents.worker`.
- Remove it, with its tables, Redis, and SeaweedFS, once the action core works. That needs a migration and a check for remaining users.
