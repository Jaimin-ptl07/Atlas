# SeaweedFS via its S3 API for object storage

> **Scope:** legacy document pipeline only (ADR-0012).

Uploaded PDFs and OCR result artifacts need a home outside Postgres. We run single-node SeaweedFS (`weed server -s3`: master+volume+filer+S3 gateway in one container) and access it through boto3 with a custom `endpoint_url`.

## Considered Options

- **Postgres `bytea`** — rejected: atomic with the row, but bloats the database we deliberately keep lean.
- **Filesystem volume** — rejected: simpler, but not production-shaped and hostile to multi-host deployment.

## Consequences

- A crash between object PUT and row commit leaves an orphaned object; garbage collection is deliberately out of scope for M4.
- Using the S3 API (not SeaweedFS's native Filer API) keeps the storage client swappable to real S3/MinIO unchanged.
