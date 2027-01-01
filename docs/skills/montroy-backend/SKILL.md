---
name: montroy-backend
description: Develop, design, debug, test, audit and verify the MonTroy (EquiTerm 2.0) backend, including FastAPI, market-data contracts, portfolio accounting, simulation, strategies, recorded replay, AI adapters, PostgreSQL/Redis and GitHub Actions. Use for backend architecture, implementation, bug fixes, engineering reviews, acceptance criteria, or status updates in the MonTroy repository.
---

# MonTroy Backend Engineering

## Establish scope and evidence

- Confirm working directory, branch, commit and working-tree status before editing. Do not switch branches, commit, push, or discard changes without authorization. If the requested feature is absent on this branch, ask which branch to use.
- Read `README.md`, `docs/03_Master_Engineering_Issue_Register.md`, the relevant contracts in `docs/`, the actual source and tests, and `.github/workflows/ci.yml`. Connect work to DATA, SIM, AI, BE, SEC or OBS issue IDs.
- Distinguish proposed, implemented but unvalidated, locally validated, externally reviewed, and target-environment verified. A passing subcriterion is not evidence of full issue closure. The register must reflect the current implementation, not aspirations.
- Ask about unresolved product scope, market choice, data licensing or mathematical decisions that materially affect the work. Use synthetic data by default; no real trades, production services or private credentials in tests.

## Consult relevant skills before acting

Read the named skill instructions when available; use only applicable skills, not every skill at once. If one is unavailable, report that and use the project's contracts and equivalent checks. Do not claim to have invoked an unavailable skill.

| Situation | Skills to consult |
|---|---|
| New feature or architecture | `superpowers:brainstorming`, `superpowers:writing-plans`, `ecc:backend-patterns`, `ecc:api-design`, `ecc:context-and-decisions` |
| Downstream impact and documentation | `ecc:change-impact`, `ecc:docs-governance`, `ecc:module-governance` |
| Implementation, fixes or refactoring | `ecc:tdd-workflow` or `superpowers:test-driven-development`; `ecc:coding-standards` |
| Investigate failures | `superpowers:systematic-debugging` |
| Review before completion | `ecc:verification-loop`, `superpowers:verification-before-completion`, `superpowers:requesting-code-review` |
| FastAPI contract review | `ecc:source-command-fastapi-review`, `ecc:api-design` |
| New security boundary, auth, provider or export | `codex-security:threat-model`, `ecc:security-review`, `codex-security:security-diff-scan` |
| Security audit and remediation | `codex-security:security-scan`, `codex-security:fix-finding`, `codex-security:verify-fix` |
| Reinforcement-learning work | `ecc:mle-workflow`; use `ecc:eval-harness` for AI-assisted development or agent workflow evaluations, not as a substitute for financial-model validation |
| Browser/backend integration, later | `ecc:e2e-testing`, `ecc:frontend-patterns`, `frontend-design:frontend-design` |

Do not use competitive-market benchmarking skills in place of software performance measurement. Benchmark with fixed features, fixtures, versions, hardware, warm-up and a documented baseline.

### Emil Kowalski design skills

For frontend work, load the installed skill that matches the interaction. Use
`emil-design-eng` for control feedback and motion decisions, `break-ui` for
schema-backed extreme and empty states, and `fix-layout-shift` for async content
that moves controls. Use `prototype` for alternative interaction designs,
`pick-ui-library` for a new primitive, `choreograph` for coordinated transitions,
`gestures` for touch-driven controls, and `improve-animations` for an existing
motion pass. Apply platform-specific skills when the target platform calls for
them. Verify real browser flows, including keyboard focus, narrow layouts and
reduced motion where relevant. Keep test-only fixtures out of production UI.

## Required engineering workflow

### Selecting the next increment

When asked to build the next thing, read the current register and working tree;
do not treat historical chat test counts or statuses as current evidence. Prefer
unfinished P0 dependencies that close an existing acceptance gap before opening
another feature. State the selected scope and why it is next. Implement and verify
that scope; distinguish a completed increment from full issue closure. A status
or planning request alone does not authorize starting every suggested workstream.

### Parallel work

Use parallel implementation when the user authorizes it and the tasks have
independent contracts and file ownership. Otherwise describe the proposed split.
Assign one owner per shared module, schema, migration and register. Give each
worker the issue, acceptance criteria, allowed files, dependency assumptions and
required handoff evidence. Workers should report interface needs rather than
editing another worker's files. Use separate worktrees when available and useful;
in a shared checkout, enforce disjoint write sets.

Keep accounting, replay semantics and version changes under one integration
owner. Timeout/runtime work can proceed separately from risk-policy work if their
interfaces are agreed. UI design can use the existing JSON schema without editing
execution code. RL feature/action/reward specification may proceed alongside
these tracks; training remains gated by data licensing and feature/execution
contracts. Do not duplicate settlement logic in a training implementation.

Integrate dependency changes sequentially, rerun the affected suites and the full
regression after integration, and check recording compatibility when financial
semantics change. Parallel worker passes alone are not integration evidence.
Summarize outcome, verification, remaining gaps and commit/push state briefly.

1. Define a single issue or coherent scope; write acceptance criteria, constraints, input/output contracts, error semantics and dependencies. Confirm decisions that modify economic behavior.
2. Design first when tradeoffs matter. Prefer minimal, maintainable changes that preserve existing public contracts. Document design choices in the matching issue contract.
3. Write a failing regression or acceptance test (RED). Verify it fails for the intended reason. Implement the smallest correct fix and rerun (GREEN).
4. Add appropriate independent reference, property, stateful, metamorphic, contract, fault-injection or regression tests. Avoid tests that merely duplicate implementation formulas.
5. Verify focused and full suites, inspect the diff and applicable coverage, lint, type, dependency, security and integration checks. Report unavailable tooling as blocked, not passing.
6. Update the issue register and contracts with measured evidence and remaining acceptance criteria. Preserve old replay versions and data contracts; do not silently change canonical outputs or numerical policy.
7. Report actual test counts, new guarantees, known limitations, uncommitted changes, and checks not run. Do not declare production readiness solely from local tests.

## Financial and data invariants

- Represent money in integer minor units, with integer quote price and scale. Apply documented aggregate half-even rounding. Do not use binary-float arithmetic for settlement. Enforce portable bounds; reject boolean and fractional values for strict integers.
- Preserve immutable historical states. Only closed candle prefixes are visible to a strategy. Respect next-candle execution, stops, deterministic event order, expiry, slippage and fee semantics. Do not silently introduce real liquidity claims or strategy-specific execution models.
- Independently reconcile cash, holdings, fees, fills and equity after each event. Rejection must not change balances or charge fees. Range failure must preserve prior successful events according to the accounting contract.
- Validate provider identity, exchange, interval, chronology, schedule coverage, duplicates, OHLC, adjustment and provenance at the boundary. Keep freshness, completeness, origin and availability separate. Do not treat partial or incompatible data as complete. Verify real-provider licensing, coverage and quotas before enabling it.
- Preserve deterministic snapshots, pinned engine/schema versions, checksums and exact canonical financial bytes. A checksum detects integrity mismatch, not authenticity. Confirm backward compatibility using independent vectors.
- Treat AI output as untrusted: validate action, instrument, allocation, timestamp and format; invalid output and ordinary inference failure must produce the documented HOLD fallback. Hard timeouts and runtime isolation require a separately implemented and tested boundary. No live inference calls in default CI.
- Never expose credentials, private logs, personal financial data, raw provider errors or unlicensed market data in output, tests or artifacts.

## Test-design matrix

| Category | Required tests |
|---|---|
| Unit/regression | Hand-calculated results, rounding ties, zero values, strict types, limits, overflow, rejected orders, stop gaps, expiry |
| Property-based | Hypothesis comparing settlement/rounding to independent `Fraction` arithmetic; nonnegative balances, atomic rejection, adverse quote rounding, input boundaries |
| Stateful | Rule-based generated BUY/SELL/HOLD and invalid sequences; reconcile after each event; eventually test pending-order limits, cancellation and reservations when supported |
| Metamorphic | Changing future candles cannot change earlier decisions; equivalent price rescaling under documented constraints; exact replay repeatability; altered snapshot fails checksum |
| Provider contract | Fake providers returning wrong identities, duplicate, unordered or unscheduled timestamps, missing coverage, malformed OHLC and conflicting metadata; simulate outages and quota failures once supported |
| AI failure/fuzz | Invalid/oversized JSON, nonfinite values, wrong instrument, invalid allocation, stale timestamp, repeated errors, recovery and redacted diagnostics; deadline tests only once a runtime boundary exists |
| Mutation | Deliberately break fee sign, rounding ties, oversell protection, stop eligibility, identity and checksum. Require focused tests to fail. Use the isolated `scripts/check_financial_mutations.py`; report it as a targeted mutation gate, not a global score |
| Integration | Isolated Compose stack: health, capabilities, complete response-body, candle chronology and checksum; PostgreSQL/Redis readiness. Add actual cache/database/fallback tests after integrations exist |
| Cross-platform | Same deterministic fixtures on supported OS; compare canonical bytes across implementations once a browser backend exists |
| Performance/resilience | Fixed workload and baseline, runtime/memory measurements, resource bounds, provider/Redis outages, retries and recovery |

Use `MONTROY_HYPOTHESIS_PROFILE=montroy-nightly` for deeper generated tests. Keep default tests bounded and deterministic. Record failing examples as regressions. Coverage is a floor, not proof of correctness.

## CI and verification

- Run the repository's pinned checks on PRs: Python regression with strict pytest configuration, branch coverage, static correctness, installed dependency compatibility, dependency audit, secret and workflow checks, Docker HTTP contract, and supported OS matrix. Add one type checker after a clean baseline. Proposed coverage gates: 80% overall, 95% critical modules once measured. Never claim coverage before measuring.
- Schedule deep generated tests and targeted mutations; add full mutation, randomized-order tests, performance regressions and container security scans once their compatible tools and baselines are established.
- Prefer full commit SHA/action lockfiles and reviewed container digests; do not use unreviewed floating releases. Use read-only permissions, bounded timeouts and isolated test resources. Do not access live markets or production databases in pull-request checks.
- No hiding failures with broad ignores, skipped critical tests or `continue-on-error`. Do not enforce new thresholds before establishing and documenting the baseline. Require branch protection only after the repository owner approves and remote CI proves the gates work.

## Completion checklist

- [ ] Correct branch, scope, issue IDs and acceptance criteria confirmed.
- [ ] Failing regression reproduced and fixed; economic semantics preserved.
- [ ] Independent financial verification and relevant failure-mode tests added.
- [ ] Focused/full suite results and actual coverage reported.
- [ ] Lint, types, security, dependency, workflow and integration checks verified or marked blocked.
- [ ] Docs and issue register reflect evidence, approvals and outstanding acceptance work.
- [ ] Diff checked; no secrets, unintended changes or unapproved commits.
- [ ] Remote CI, external reviews and target-environment verification reported separately.
