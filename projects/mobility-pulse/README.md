# Mobility Pulse

**A synthetic fleet incident-triage dashboard.** Replay an hour of Dallas-themed route telemetry, identify stale or slow routes, then narrow the investigation to a single route. This is an original portfolio project, not a live transit system or coursework repository.

![Mobility Pulse dashboard showing two triaged route incidents](docs/dashboard.png)

## Run it

Prerequisites: Node.js 22.13+ (24 recommended) and npm. Python 3.12 is only needed to regenerate the example data.

```bash
npm ci --ignore-scripts
npm test
npm run dev
```

Open the local URL printed by Vite. Use `npm run build` to run TypeScript checks and build static files into `dist/`. Serve that directory via HTTP; the fetch does not work when double-clicking the HTML file. The production bundle uses relative paths to support hosting under a project subdirectory.

## 60-second walkthrough

1. At the default 15-minute window, **Knox–Henderson** is offline: its heartbeat stopped 6m 30s before the replay cutoff. Note that its visible history is not mistaken for availability.
2. **Arts District** remains online but degraded. Click its **Inspect** button to see the isolated latency trend and timeout rate.
3. Switch to 60 minutes to see the incident against an earlier baseline. Expand **View chart data** to read every bucket without using the graph.
4. Select **SMU Express** as a comparison and return to **All routes**. The fixture contains 581 unique events and three intentionally duplicated deliveries.

## Technical decisions

| Concern | Decision |
|---|---|
| Data source | Python standard-library generator; default seed 42; five fictional service routes; no credentials or external APIs. |
| Validation | Normalize unknown JSON at the network boundary; enforce registered routes, bounded inputs, valid UTC timestamps, and integer latency. |
| Replay correctness | Exact duplicate IDs are folded once. A conflicting ID fails explicitly. Observations are sorted; filters include the exact start and end timestamps. |
| Incident classification | Missing last sample or last heartbeat over two minutes old is offline. Otherwise, classify as degraded at ≥5% timeouts or successful-response p95 ≥240 ms. |
| Interpretation | Timeouts are counted separately. Empty buckets and all-timeout buckets have no p95; the graph breaks at missing values rather than drawing a false zero. Percentiles use nearest rank. |
| Accessibility | Named native filters, text statuses, a semantic route table, and an expandable table alternative to the SVG chart. |

`backend/generate.py` creates `public/telemetry.json`. `src/telemetry.ts` owns validation and reporting (network-independent pure logic). `src/main.tsx` owns loading, retry, presentation, and filters. `tests/telemetry.test.ts` covers invalid records, exact and conflicting duplicates, percentile math, missing data and incident boundaries.

## Verification

```bash
npm run data              # Regenerate the fixture using Python
npm test                  # Seven Node test-runner regressions
npm run build             # Static typecheck + production build
npm audit                 # Check this lockfile against npm's live advisory database
npm run test:browser      # After build; requires an installed Chromium
```

For the optional browser check, set `CHROMIUM` to your executable if it is not on PATH. The check serves the built app on an ephemeral loopback port under `/replay/`, injects one intentional fixture outage, and checks retry, route drilldown, time-range selection, the chart data table and mobile width. Set `DASHBOARD_SCREENSHOT` to an output path to save a desktop capture. Do not disable Chromium sandboxing on a normal workstation. If integrating CI into a monorepo, run the npm and Python commands from this directory.

## Role alignment and follow-through

This project was inspired by [Further’s Dallas Graduate Program: Entry Level Developer 2027](https://job-boards.greenhouse.io/furtherearlycareer/jobs/8906198002), particularly the TypeScript/Python/Git foundations, clean implementation, and review of AI-assisted output. Further does not sponsor or endorse this project.

**Review notes:** AI assisted with scaffolding and implementation. Verification used repeatable checks: regression tests include conflicting IDs and exact threshold cases, the TypeScript check corrected a sample typing issue, and a dependency audit led to Vite 7.3.8 and an esbuild 0.28.1 override before rerunning verification. An audit result is point-in-time, not a security guarantee. Review and rerun the project before describing it as your own work in an interview.

**Extension challenges:** (1) Add a Python HTTP endpoint and SQLite persistence for timestamped replay sessions, preserving the validation contract. (2) Simulate 10,000 events and measure the hot path before optimizing. (3) Add an alert acknowledgment state with a persistence and concurrency test. No production hosting, authentication, persistent backend, or live data integration is claimed.
