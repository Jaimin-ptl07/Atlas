# Store action input, except fields the caller marks sensitive

Atlas stores an action's input, because policy is evaluated again at approval and at claim, and reviewers must see what they approve. Before storing it, Atlas replaces every field the caller marked sensitive with a marker. A policy rule that reads a marked field denies the action.

We considered storing only the fingerprint, which keeps the least data but makes later policy checks and meaningful approvals impossible. We also considered storing everything, which would put customer secrets and personal data in Atlas by default.

## Consequences

- Unmarked fields are stored as sent. Callers must know which fields are sensitive.
- Marked values still reach the Atlas server, which computes the fingerprint from the full input. They must never be logged or stored.
- Reviewers see that a field was hidden, not its value.
- The fingerprint covers marked values, and small values can be guessed from it, so it stays as sensitive as the input.
