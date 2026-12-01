# Policy Diff | OpenAPI contract guard

Stop a release when an existing client can no longer send the same request or read the same response. This dependency-free Python CLI compares two local OpenAPI JSON snapshots, reports stable finding codes and locations, and returns a CI-friendly exit status. The included contracts describe a **fictional** wireless inventory service.

**Job signal:** Cisco listed [Software QA Engineer I, req. 2030253, in Richardson](https://careers.cisco.com/global/en/entry-level-jobs?from=20&rk=l-entrylevel-roles&s=1) with wireless-platform test planning, automation and behavior analysis. The project demonstrates those QA skills against versioned API fixtures, not a Cisco system. The [role description](https://talentbridge.cisco.com/pt-br/job/software-qa-engineer-i-full-time-united-states-57467) notes prospective hiring; this project does not imply a confirmed vacancy or endorsement.

## Run

Use Python 3.11+; no pip install. On Windows, substitute `py` for `python` if needed.

```sh
python -m unittest -v
python contract_guard.py fixtures/baseline.json fixtures/compatible.json
python contract_guard.py fixtures/baseline.json fixtures/breaking.json --format json
```

| Exit | Result |
|---:|---|
| 0 | Compatible in the supported profile |
| 1 | Breaking changes found |
| 2 | Invalid, unsupported or unreadable input; do not treat as a pass |

The passing fixture adds an operation and an optional query parameter and widens a request enum. The failing fixture produces **six findings**: a narrowed request enum, a newly required request field, a removed response property, a response property no longer guaranteed, an expanded response enum, and a new 429 outcome. Files are read locally, capped at 1 MiB each, and there is no reference fetching, network setup, or runtime probing.

## Put it in CI

Check the approved baseline in as a release artifact. Diff the proposed snapshot before deploying it and preserve the JSON report even if validation fails. A single CI job can run both the unit tests and this command:

```sh
python contract_guard.py contracts/released.json contracts/candidate.json --format json > contract-report.json
```

Exit 1 should block the release or go through an intentional compatibility decision; exit 2 means fix the input or the tool's coverage before taking a decision. Do not use `|| true` in the real release gate. This repository does not include a GitHub Actions workflow for Policy Diff. To add one, run the unit tests and both fixtures from `projects/policy-diff`, asserting exit 0 for the compatible fixture and exit 1 for the breaking fixture.

## Why request and response rules differ

- **Requests:** The candidate must still accept inputs the baseline allowed. An enum can grow, but a previously valid value cannot disappear. Requiring a previously optional field is breaking.
- **Responses:** A baseline client may reject new enum values or fields it was never told about. Response fields have an additional conservative promise: removing even a documented optional field is flagged. Adding a documented property is breaking because old objects are required to be explicitly closed. Added status codes are reviewed as potential surprises; the tool conservatively marks them breaking.
- **Routing:** A method and path form an operation identity. Removing it is breaking; adding an operation is not. Removed documented query parameters are treated as breaking even if a particular server might silently ignore them.

## Supported profile, not a general OpenAPI validator

Only OpenAPI 3.0.x JSON with operation-level path/query parameters, explicit 100–599 response codes, inline `application/json` request/response schemas, and closed objects is supported. Inline schemas support string, integer, boolean, arrays and nested objects; scalar enums are supported. This project checks wire compatibility only, not generated SDK names, behavior or performance.

Unsupported semantic constructs, including references, authentication, nullable schemas, allOf/oneOf, validation bounds, default status responses, headers, YAML, and permissive or schema-valued additional properties, are rejected with exit 2 rather than silently ignored. This intentionally narrow profile is suitable as a learning project or tightly scoped CI check, not authoritative validation for arbitrary OpenAPI files.

Ten tests cover the CLI exit codes, stable JSON sorting, request/response variance, route and operation removal, schema pointer escaping, missing and malformed inputs, and fail-closed behavior. An interview follow-up would be adding local-only reference resolution with cycle detection, then extending the matrix without making unverified compatibility claims.
