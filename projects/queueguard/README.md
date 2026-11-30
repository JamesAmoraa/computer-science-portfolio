# QueueGuard

A durable dispatch queue that keeps duplicate shipment requests from creating duplicate jobs and recovers work when a worker stops responding. The local demo uses fictional identifiers and no external service. It is not a real fuel dispatch system.

**Role signal:** [Gravitate Energy’s Dallas entry-level Software Engineer posting, Summer 2027](https://recruiting.paylocity.com/Recruiting/Jobs/Details/4491069) emphasizes Python, APIs and databases, automated testing, monitoring and comfort explaining engineering decisions. This independent project exercises each one without using the employer’s data or code.

## Run

Python 3.11 or later, no Python packages or paid services required. On Windows, substitute `py` for `python` if needed.

```sh
python demo.py
python -m unittest -v
python queueguard.py --db dispatch.sqlite3 --port 8765
```

The demo runs four concurrent clients over real HTTP and uses a disposable DB. The standalone server binds only to `127.0.0.1` and keeps jobs on disk. Stop it with Ctrl+C.

## HTTP interface

All POST bodies use `application/json`. Each response includes `X-Request-ID`, which appears in the structured logs. Paste the URLs for GETs into a browser, or use the demo as a working cross-platform client example.

| Request | Input / result |
|---|---|
| POST `/jobs` | Header `Idempotency-Key: dispatch-01`, body `{"shipment_id":"SHIP-001","depot":"DAL-WEST"}`. First submission returns 201; same key and same data returns 200 with the existing job; same key and different data returns 409. |
| POST `/claim` | Body `{"lease_seconds":30}`; returns `{"job":null}` if nothing is ready, or a job with a single-use lease token. |
| POST `/jobs/{id}/settle` | Body `{"token":"<current-token>","success":true}`. Use false to request retry; expired or superseded tokens receive 409. |
| GET `/jobs/{id}` | Current job state, payload, attempts and timestamps, never the token. |
| GET `/health` | SQLite readiness; returns 503 if storage is unavailable. |
| GET `/metrics` | Job counts by state plus the age in seconds of the oldest ready job. Delayed retries and leased jobs do not count toward this age. |

## Behavior worth explaining

- **Concurrent requests:** A unique idempotency key plus `BEGIN IMMEDIATE` makes lookup and creation atomic. The same transaction boundary protects selecting and leasing the next ready job. SQLite serializes writes on purpose; this is appropriate for a small, single-host demo.
- **Worker crash:** A claim increments attempts. Unfinished work is made eligible again after expiration, with a new token. A stale worker cannot change another worker’s lease. Expired work is reconciled on the next claim, lookup, or metrics request; there is no background timer.
- **Retries:** Explicit failures wait 2 then 4 seconds; the third failed or expired claim becomes dead. Ready jobs are ordered by eligibility time, creation time, and ID.
- **Guarantee:** At-least-once work delivery, not exactly-once side effects. A worker might perform a downstream action then crash before settling. The downstream system should use its own idempotency key. If a settlement reply is lost and retry returns 409, read the current job state to determine whether it completed.
- **On-call evidence:** Start with the ready age to distinguish backlog from a transient volume spike, then inspect dead and leased counts. Match each request to its log ID. Logs omit request bodies, keys and lease tokens.

## Verification and next iterations

The eight test scenarios exercise real loopback HTTP and SQLite, including concurrent submits and claims, expiry fencing, exhaustion, backoff, restart persistence and rejection of bad requests. Tests use an injected clock instead of waiting. A small GitHub Actions workflow runs the same test and demo commands when this is a standalone repo.

No external authentication, TLS, distributed workers, production load or exactly-once shipping is claimed. Do not place this development server behind a public endpoint. Next milestones: independent expiry sweeper, token-bound lease renewal, dead-letter handoff audit, and a benchmark that reports throughput and p95 under controlled contention. AI assisted with implementation; rerun the checks and explain the transaction and delivery guarantees before presenting your work.
