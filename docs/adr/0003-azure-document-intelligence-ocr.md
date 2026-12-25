# Azure Document Intelligence prebuilt-layout for the OCR stage

> **Scope:** legacy document pipeline only (ADR-0012).

The first Processing Stage turns an uploaded PDF into text. We chose the `prebuilt-layout` model: `document.content` receives the concatenated page text, and the full analyze-result JSON is persisted as `{uuid}.ocr.json` in object storage so the planned stage 2 (LLM invoice processing) gets tables and reading-order structure without re-OCRing.

## Considered Options

- **prebuilt-read** — rejected: flattens away tables and layout structure the invoice stage will need.
- **prebuilt-invoice** — rejected: premature structured field extraction; stage boundaries stay clean (OCR ≠ understanding).

## Consequences

- The Azure SDK is sync; the worker calls it via `asyncio.to_thread`.
- Handler errors are classified: retryable (429/5xx/network — normal attempts cycle) vs non-retryable (corrupt/encrypted PDF, auth/config — straight to terminal `failed`).
