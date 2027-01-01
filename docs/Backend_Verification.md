# MonTroy backend verification plan and evidence

Date: 2027-01-01. Base: `08cd88f` on `codex/pr-002-strategy-interface`.

## Scope

Hardening increment, not a change to financial execution semantics or a claim of
production readiness. Use [the backend skill](skills/montroy-backend/SKILL.md) for
future engineering changes. The engineering issue register remains authoritative
for full issue acceptance. A test case count is not code coverage.

## Local verification

| Check | Evidence |
| --- | --- |
| Baseline before change | 313 passing tests in the previous repository review |
| Provider contract RED | 14 new failing cases, 4 passing cases before the gateway correction |
| Provider and existing gateway suite GREEN | 55 passed |
| Full regression after hardening | 343 passed, 0 failed (strict markers/config) |
| Extended profile | 342 passed, 0 failed before adding the final fixed golden snapshot digest; that final vector is covered by the regular suite |
| Generated accounting | Independent rational arithmetic; adverse quote rounding, rescaling, rule-based settlement sequences and rejection atomicity |
| Generated replay | Reconcile each close independently, future-price isolation, exact recording round trip, altered snapshot rejection, generated stop gap/touch/expiry |
| AI-output fuzzing | Invalid UTF-8, generated invalid allocations including non-finite floats, consecutive inference errors and recovery |
| Targeted mutation gate | 6 of 6 deliberate defects detected: half-even tie, fee sign, oversell, stop equality, snapshot checksum, provider identity |
| Live local HTTP contract | Passed against a temporary local Uvicorn gateway, including health, capabilities, 26 ordered candles, request fields, checksum, repeated bytes and invalid exchange |
| Compose definition | `docker compose config --quiet` passed; Docker engine unavailable, actual Compose startup not performed |
| Workflow syntax | YAML parsed locally; actionlint and remote execution not yet verified |
| Skill document | Valid YAML frontmatter with name and description; draft for manual upload, not installed |

## Test and CI structure

| File | Verification |
| --- | --- |
| `tests/test_provider_contract.py` | Malformed and contradictory provider data; schedule and ordering; partial responses; fixed v1.1 golden snapshot digest shared by Linux and Windows jobs |
| `tests/test_financial_properties.py` | Exact independent rounding and settlement invariants; state machine |
| `tests/test_replay_properties.py` | Generated ledger/replay/stop cases and metamorphic checks |
| `tests/test_model_strategy.py` | Generated malformed AI outputs and failure recovery |
| `tests/conftest.py` | Deterministic PR profile (100 examples, 30 stateful steps); extended nightly profile (500 examples, 60 steps) |
| `scripts/check_financial_mutations.py` | Controlled targeted mutations in an isolated temporary working copy; requires baseline pass and real test failures |
| `scripts/check_gateway_http.py` | Actual HTTP response-body, checksum, chronology, capability, and empty/error-contract checks |

## 2027-01-02 regression follow-up

On the current `codex/pr-002-strategy-interface` checkout (base `7d81cf7`,
including pre-existing uncommitted RL and rule-builder work), fixed five
regressions and added 17 cases across provider contract and strategy tests.

| Defect | Regression evidence |
| --- | --- |
| Unfinished bars marked complete | One or all bars unfinished are excluded; partial, uncacheable, and replay produces no decisions or fills. |
| Overlapping schedules accepted | Reject before fetching provider candles; adjacent non-overlapping UTC instants remain valid across a DST fold. |
| Candles outside request dates accepted | Reject earlier/later exchange-local dates, accept a valid local date that differs from the UTC date. |
| Blank instruments accepted | Reject whitespace-only request objects and HTTP queries; preserve nonblank instrument identity. |
| Custom strategy exceeds allocation cap | Reject above-cap decisions, including zero caps; permit equal/lower allocations and verify disposal. |

RED: 11 reproducible failing cases (70 passed). GREEN: 81 focused cases passed
before adding two additional positive boundary cases. Full strict suite: **393
passed**, with **97% combined statement/branch coverage** and 100% for the
gateway and common strategy runner. Extended nightly profile: **393 passed**.
All **11/11 targeted mutations** were killed (the original six plus the five
listed above); critical Ruff checks passed. Linux/remote CI and Docker startup
were not verified in this follow-up. No commit, push or branch protection changes.

```powershell
python -m pip install -r requirements-test.txt
python -m pytest -q --strict-config --strict-markers
python -m scripts.check_financial_mutations

$env:MONTROY_HYPOTHESIS_PROFILE = 'montroy-nightly'
python -m pytest -q --strict-config --strict-markers
Remove-Item Env:MONTROY_HYPOTHESIS_PROFILE
```

New CI jobs run the Linux/Windows Python matrix, collect branch-coverage and
JUnit reports, check installed dependency compatibility and selected critical
Ruff rules, audit dependencies, lint workflows, scan secrets with redaction, and
validate actual Compose gateway HTTP responses. The scheduled/manual job runs
extended generated tests and targeted mutation testing. Scheduled runs execute on
the default branch after the workflow is merged. No branch protection is changed.

## Deferred and blocked verification

- Coverage, Ruff, dependency audit, actionlint, Gitleaks and container startup
  require their first successful CI run (the local quality tools were absent and
  Docker daemon was unavailable). The workflow uses pinned version tags, not
  verified immutable image digests or action commits; review/pin these before a
  production gate. Dependency and tool compatibility must be confirmed in CI.
- Baseline branch coverage before enabling a threshold (proposed 80% overall,
  95% on critical accounting and execution modules); add a single type checker
  once existing types are baselined. Do not hide failures with broad ignores.
- The controlled mutations are not a comprehensive mutation score. Extend
  mutation coverage with a compatible tool, random test ordering and performance
  regression limits when a measured baseline and compatible tooling exist.
- Real provider identity/metadata, authoritative calendars, quotas, Redis outage,
  database persistence, API authentication, multi-stock portfolios, browser
  parity and RL hard inference deadlines need their own implemented contracts and
  tests. Current gateway rejects real candle origin rather than mislabelling it.
- The gateway checks consistency within a synthetic snapshot but does not prove
  currency/timezone or the schedule against an official market calendar. Real
  provider metadata and ground truth remain open. Cross-runtime replay results
  are not yet established.
- Explicit owner approval and external CI evidence are still required before
  requiring branch protection or declaring production readiness.
