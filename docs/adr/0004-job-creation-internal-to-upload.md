# Job creation is internal to document upload

> **Scope:** legacy document pipeline only (ADR-0012).

With PDF-only ingestion (M4), jobs are born exclusively inside the upload transaction. There is deliberately no `POST /jobs`: clients create work by uploading documents, and `GET /jobs/{id}` remains only as a read-only observability surface (attempts, error, retry state). The absence is intentional — key-owns-identity idempotency and pipeline ownership live in the upload path. Reprocessing, if ever needed, should return as `POST /documents/{id}/reprocess`, not a generic job creator.
