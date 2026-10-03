# Atlas

Atlas turns uploaded source documents into knowledge: documents are ingested, transformed asynchronously by workers, and their derived text feeds later analysis.

## Language

**Document**:
An uploaded PDF together with its derived text and processing state. Documents enter Atlas only through upload.
_Avoid_: File, attachment, record

**Job**:
A durable unit of asynchronous work that moves a Document through one Processing Stage. It is persisted before anything processes it.
_Avoid_: Task, process (overloaded with OS/process meaning)

**Processing Stage**:
A named transformation in the document pipeline. The first stage is OCR; further stages are defined after it.
_Avoid_: Step, phase

**Worker**:
An independent consumer that claims queued Jobs, runs their Processing Stage, and records the outcome.
_Avoid_: Service (overloaded), thread

**Job Status**:
The lifecycle states of a Job: queued, running, completed, failed. A failed attempt returns the Job to queued until retries are exhausted; only then is failed terminal.
_Avoid_: State (reserved for Documents)

**Document Status**:
The lifecycle states of a Document: processing, ready, failed. Mirrors the outcome of its current Processing Stage.
_Avoid_: State (reserved for Jobs)

**Idempotency Key**:
A client-supplied identity for a Job submission; the same key always returns the original Job, never a duplicate.
_Avoid_: Request ID, dedupe token

**Lease**:
A Worker's time-limited claim on a running Job; an expired Lease returns the Job to queued for reclaim.
_Avoid_: Lock (reserved for database row locking), timeout
