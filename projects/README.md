# Portfolio lab roadmap

These are separate AI-assisted starters with public, synthetic fixtures, not company systems. Keep them in this repository and progress them through small vertical slices with a reproducible run, a test and a short tradeoff note.

| Slice | Output | Done when |
| --- | --- | --- |
| 1. Reproduce | Run each project on Windows; record tool versions and outcomes | The dashboard reproduces a replay, all tests pass, and a fresh quick training report is saved. Cloud results are labeled separately. |
| 2. Own a model change | Add a recall-constrained validation threshold and compare it against F1 | A regression test prevents threshold selection on test data, and both false alerts and missed incidents are reported on an untouched later holdout. |
| 3. Connect the projects | Display latency-rule and model disagreement in Mobility Pulse from a versioned synthetic replay | An integration test rejects a broken record, surfaces a stale score and verifies that no test labels are loaded into the dashboard. |
| 4. Add persistence | Adapt QueueGuard to store and process review actions in a local SQLite-backed API | A reload preserves an acknowledgment, repeated requests are idempotent, and a conflict test shows the system's behavior. |

Suggested first demo: identify an incident in the replay, inspect its evidence, then explain why better average precision in SignalBench can still miss more incidents at a fixed cutoff.
