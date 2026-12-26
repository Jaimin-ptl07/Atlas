# Financial correction

An agent proposes to correct a value that was extracted from a report. An analyst approves
exactly that change, with its source in view. The change happens once, even if the process dies
at the worst moment.

Here the effect is in **your own database** instead of at a provider, which makes the outcome
easy to prove:

1. `atlas.action(...)` runs the change only with a current approval for exactly this content.
2. One local transaction changes the value and adds the action's ID to `processed_actions`.
3. The SDK reports the outcome. If the process dies first, Atlas notices that its lease ran out
   and records the outcome as unknown.
4. The lookup finds the ID in `processed_actions`, and the action has succeeded.

`correction.py` is the whole pattern, with SQLite to keep it short. `test_correction.py` kills
the process between steps 2 and 3. Run it with `scripts/with-atlas.sh scripts/example-test.sh`
in the repository root.
