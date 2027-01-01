# Master Engineering Issue Register v1.1

Status: DRAFT
Last updated: 2027-01-01

*EquiTerm 2.0 (placeholder name) · 12 December 2026 · Companion to the PRD v0.3 and AI Trading Agents v0.1*

## How to use this register

The PRD says what we want to build. This register tracks the engineering problems, the preferred solution for each, priorities and how we will know a solution works. It is the single source of truth for unresolved engineering issues. Other documents should reference issue IDs instead of repeating solutions.

**Rules**

- Every solution here is **Proposed**. None is validated until research, a prototype, a benchmark or an automated test says so.
- Priorities: **P0** = decide or build before anything else. **P1** = needed for a reliable MVP. **P2** = later or optional.
- Status values: Open, In progress, Implemented unvalidated, Validated.
- Every issue has: ID, problem, proposed solution, priority, status, dependencies, acceptance criteria. For P0 items, add alternatives, validation method and evidence in the matching design document once work starts.
- IDs are permanent. If a decision replaces an earlier one, note “Supersedes ID” in the design document or ADR.
- AWS, Cassandra, Rust and WebGPU stay conditional until measurements justify them.

## Changes in v1.1

- **Dependencies fixed:** SEC-002 no longer depends on PROD-005 (PROD-005 now depends on SEC-002). SEC-001 starts before auth implementation. DATA-005 and SIM-006 are now P0 because P0 items depend on them. AI-010 applies only once a text-processing AI feature ships.
- **DATA-003:** one status enum replaced by four fields (freshness, completeness, origin, availability).
- **DATA-002:** now covers client-side dataset delivery and offline browser caching, and uses ALLOWED, RESTRICTED, PROHIBITED, UNVERIFIED per permission.
- **AI-011:** now about whether the data licence permits ML training and derived weights (P0, before any training). Model and runtime licences moved to new AI-013 (P1).
- **SIM-007:** compares canonical financial results only, not volatile metadata.
- **Acceptance criteria** made measurable for BE-001, BE-003, BE-005, BE-009, OBS-001 and BRW-001. The numbers themselves must be set before the matching tests (see the end of this document).
- **Added:** DATA-012, AI-013, accepted single points of failure, and a list of numbers to set.

## Workstreams (suggested order)

1. Product scope and market choice
2. Market data research (providers, quotas, licensing)
3. Market Data Gateway design
4. Simulation mathematics (strategies, fees, timing, accounting)
5. Simulation architecture (interfaces, dataset format, browser execution)
6. Authentication and database access
7. Reinforcement learning specification
8. Database architecture
9. Frontend design (can run in parallel from the start)
10. Observability
11. Security
12. Capacity and breakpoint testing
13. AWS architecture and cost

## Blocking decisions

These four unlock the most work. Settle them first.

1. **Market focus** (US, India or both) and the primary data provider. See PROD-001, DATA-001.
2. **Data licensing position** for display, storage, exports and ML training. See DATA-002.
3. **Formal definitions** of strategy math, the decision and execution timing contract, and the fill model. See SIM-001, SIM-002, SIM-006.
4. **RL feature spec and reward function.** See AI-002, AI-004.

## Superseded or conflicting passages

- PRD 10.3 (LLM trading agents deferred): replaced by AI-001. RL is the first AI agent (P1). LLM agent is a stretch (P2).
- PRD 13 (AI research assistant): removed from the MVP. Sentiment analysis stays optional (AI-009).
- PRD 12.4 and 14: exports remain non-authoritative. See SEC-002.
- PRD 7.2 “provider licensing” as a single concern: replaced by a per-permission model (DATA-002).

## Register: Data and providers (DATA)

| ID | Problem | Proposed solution | Pri | Status | Depends on | Acceptance criteria |
| --- | --- | --- | --- | --- | --- | --- |
| DATA-001 | Provider choice, quotas and coverage unverified | Audit old EquiTerm integrations, pick market first, revalidate quotas, measure real latency. Build on synthetic data meanwhile. | P0 | Open | PROD-001 | Shortlist with verified quotas, intervals, batching and coverage |
| DATA-002 | Licensing for storage, display, redistribution, derived data, exports, ML training, model weights, and client-side dataset delivery with offline browser caching | Per-permission license record on every provider and dataset, enforced by the gateway. Each permission is ALLOWED, RESTRICTED, PROHIBITED or UNVERIFIED, and UNVERIFIED counts as not allowed for public deployment. Delivering a snapshot to the browser counts as distribution. Confirm terms in writing before production. | P0 | Open | DATA-001 | Gateway blocks any action the license does not allow, including snapshot download and offline caching, covered by tests |
| DATA-003 | Stale data shown as fresh | Four separate fields on every response: freshness (fresh, delayed, stale, not applicable), completeness (complete, partial, unknown), origin (real, synthetic), availability (available, unavailable). Plus source, market timestamp and retrieved-at. UI and engine decide from these fields. | P0 | In progress | None | No response without the four status fields, source and timestamps |
| DATA-004 | Duplicate upstream calls and cache stampede | Single-flight coalescing, batching of distinct symbols where supported, randomized expiry, bounded background refresh. | P1 | Open | DATA-001 | Concurrent identical requests at the agreed test load cause one upstream call |
| DATA-005 | Quota exhaustion and provider outages | Redis quota counters, circuit breakers, stale-if-error, reserved emergency quota for priority requests, no retry storms. The quota and outage architecture is P0 because DATA-007 depends on it. Advanced hardening is tracked in DATA-012. | P0 | Open | DATA-001 | Mock outage test shows bounded retries and labeled degraded output |
| DATA-006 | Gaps, splits, dividends, holidays | Store raw and adjusted prices separately, use exchange calendars, validate coverage. Reject or flag incomplete snapshots. | P0 | In progress | DATA-001 | Snapshots with gaps are rejected or explicitly flagged |
| DATA-007 | Redis outage breaks quota tracking | Fail closed on external fetching or use conservative local rate limits. Never allow unlimited provider calls. | P0 | Open | DATA-005 | Redis-down test makes zero uncontrolled provider calls |
| DATA-008 | Incompatible fallback providers | Provider capability registry: exchanges, intervals, feed types, adjustments, licensing. | P0 | In progress | DATA-001 | Fallback only chosen when the registry marks it compatible |
| DATA-009 | Conflicting prices between providers | Keep provenance on every candle. Validate compatibility before merging. Never silently blend sources. | P0 | In progress | DATA-008 | Mixed-source snapshot lists every source and passes validation |
| DATA-010 | Snapshot download interrupted | Resumable downloads, integrity check, retry limits. | P1 | Open | SIM-007 | Interrupted download resumes and passes checksum |
| DATA-011 | Incorrect or anomalous market data | Schema validation, outlier and OHLC sanity checks, quarantine suspect records. | P1 | In progress | None | Malformed data rejected in tests |

## Register: Simulation engine (SIM)

| ID | Problem | Proposed solution | Pri | Status | Depends on | Acceptance criteria |
| --- | --- | --- | --- | --- | --- | --- |
| SIM-001 | Look-ahead bias | [Replay timing contract](SIM-001_Timing_Contract.md) for closed-candle visibility, next-open fills and dataset boundaries. | P0 | Validated | None | [Replay acceptance tests](../tests/test_simulation_timing.py) pass against the engine |
| SIM-002 | Strategy math undefined | [Draft strategy mathematics](design/03_Trading_Strategy_Mathematics.md): buy-and-hold and SMA crossover, warm-up, entry/exit, sizing and hand-calculated examples. | P0 | Implemented unvalidated | None | `test_sma_hand_reference_indicators_and_signals`, `test_buy_and_hold_hand_reference_through_engine`, `test_sma_hand_reference_through_engine_and_gap_rejection`, `test_flat_equality_and_warm_up` pass. Hand reference values are independent of strategy code; specification review remains pending. |
| SIM-003 | Strategy representation | [Rule builder and predefined strategies](SIM-003_Strategy_Rules.md) emit a versioned, validated JSON rule spec. RL models and future code strategies implement the strategy interface directly. | P0 | Validated | SIM-004 | Browser editor import and export use the execution parser. Route and template round trips, invalid and oversized input, and interpreter parity are covered by local tests. |
| SIM-004 | No common interface | Name-registered or directly constructed initialize/observe/decide/reset/dispose protocol implementations, immutable standard decisions and generic replay adapter. Risk, execution and ledger never depend on the decision source. | P0 | In progress | None | Built-in lifecycle, isolation and deterministic-decision tests pass. JSON rule strategies now use the same `run_strategy_instance` adapter; parity and lifecycle tests pass in `tests/test_strategy_rules.py`. RL integration remains outstanding. |
| SIM-005 | Money math and precision | [Portfolio accounting contract](SIM-005_Portfolio_Accounting.md) | P0 | Validated | None | Tests: equity invariant, cash conservation, position reconciliation from trade log, fee totals |
| SIM-006 | Fill realism | [Execution cost model](SIM-006_Execution_Costs.md): fixed fee, adverse basis-point slippage, full fills and [gap-aware stop-market orders](SIM-006_Stop_Orders.md). | P0 | In progress | SIM-001 | Slippage, sizing, stop triggers/event ordering and recording compatibility pass `tests/test_execution_costs.py` and `tests/test_stop_orders.py`. Evidence of the same model in RL training remains outstanding. |
| SIM-007 | Reproducibility | Immutable snapshot with checksum, pinned engine version, seeded RNG, recorded-decision replay. Execution reproducibility is mandatory: identical datasets and identical recorded decisions give identical canonical financial results. Export timestamps, timings and hardware info are excluded from the comparison. | P0 | Validated | SIM-004 | Python recorded-order playback passes the canonical result criterion; see [contract and limits](SIM-007_Recorded_Replay.md) and `tests/test_replay_recording.py`. Browser and cross-runtime compatibility remain future validation. |
| SIM-008 | Unfair agent comparison | Two modes: controlled (identical info, costs, triggers) and native (natural frequency). Kept separate. | P1 | Open | SIM-004 | Benchmark reports state which mode was used |
| SIM-009 | Orders and risk edge cases | [Replay risk controls](SIM-009_Risk_Controls.md) enforce cash, holdings, optional quantity/pending/position limits and duplicate IDs. | P0 | Validated | SIM-005 | Rejections, unchanged balances and versioned playback verified locally. |
| SIM-010 | Snapshot format undefined | Define format, compression, schema version, checksum, size cap. | P0 | In progress | DATA-006 | Format spec plus round-trip test |

## Register: Browser (BRW)

| ID | Problem | Proposed solution | Pri | Status | Depends on | Acceptance criteria |
| --- | --- | --- | --- | --- | --- | --- |
| BRW-001 | UI freezing and memory | Web Worker, typed arrays, dataset caps. Set a pass/fail threshold first. Rust/WASM only if it fails, WebGPU last. | P1 | Open | SIM-010 | Meets the time and memory limits set for a named reference device and dataset size |
| BRW-002 | Crashes and lost sessions | IndexedDB checkpoints every N candles plus an always-available export button. | P1 | Open | SIM-007 | Killed tab resumes from last checkpoint |
| BRW-003 | Storage eviction and background throttling | Request persistent storage, detect missing data, pause and resume safely. | P1 | Open | BRW-002 | Evicted data detected, user offered re-download |
| BRW-004 | Large model downloads | Quantization, caching, checksum, size warning before download. | P1 | Open | AI-001 | Download size shown before start, integrity verified |
| BRW-005 | Multiple tabs on one session | Session ownership lock (for example Web Locks API) and coordinated checkpoints. | P1 | Open | BRW-002 | Second tab cannot corrupt a running session |
| BRW-006 | Sensitive data in local storage | No auth secrets or unneeded personal data in checkpoints. | P1 | Open | None | Storage audit finds none |
| BRW-007 | Browser or hardware incompatibility | Detect capabilities before downloading models. Keep deterministic strategies available everywhere. | P1 | Open | AI-001 | Unsupported device sees a clear fallback |

## Register: AI (AI)

| ID | Problem | Proposed solution | Pri | Status | Depends on | Acceptance criteria |
| --- | --- | --- | --- | --- | --- | --- |
| AI-001 | First AI agent type | Deterministic baselines first, then a small RL policy (DQN first, PPO as alternative) exported to ONNX. LLM agent is a stretch. | P1 | Open | SIM-004 | Benchmarks B and C confirm or overturn the choice |
| AI-002 | Train/serve skew (Python vs TypeScript) | One feature spec with golden test vectors both implementations must match. Same fill model in training and engine. | P0 | Open | SIM-006 | Python and TypeScript outputs match on all vectors |
| AI-003 | RL overfitting and data leakage | Chronological train, validation and test splits. Always compare with buy-and-hold and the deterministic strategies on unseen periods. | P0 | Open | SIM-002 | Report on unseen data includes all baselines |
| AI-004 | Reward design | Candidate: return after costs, then test extra terms (drawdown, volatility). Costs already penalize turnover, so any extra penalty needs evidence. | P0 | Open | AI-003 | Chosen reward justified by experiments |
| AI-005 | Cross-device float differences | Decision replay, deterministic tie-break (prefer HOLD on near-ties), tolerance study across CPU, WASM, GPU. | P1 | Open | SIM-007 | Replay reproduces trades exactly |
| AI-006 | Invalid model output | [Validated model-decision adapter](AI-006_Model_Decisions.md) with an opt-in process deadline, ledger checks and HOLD fallback. | P0 | Validated | SIM-009 | Windows tests cover malformed outputs, real worker timeouts, worker cleanup and next-close recovery. Trained-model adoption remains part of RL integration. |
| AI-007 | Model updates breaking old sessions | Version weights, features, preprocessing and runtime independently. Store them in session exports. | P1 | Open | SIM-007 | Old session replays after a model update |
| AI-008 | LLM cost and leakage | Batched multi-stock decision per simulated day, post-training-cutoff evaluation only when the cutoff is verified (else label leakage risk), tools disabled. | P2 | Open | AI-001 | Inference budget estimated before the run starts |
| AI-009 | Sentiment reproducibility and timing | Score once at ingestion. Store score, raw output, model and prompt version, published\_at and available\_at. Simulations read stored scores only. Gemini or FinBERT behind one interface. | P2 | Open | DATA-002 | No API call during simulation |
| AI-010 | Prompt injection from news | Treat text as data, schema-validate outputs, restrict tools, enforce timeouts. Mandatory only once a text-processing AI feature ships. | P1 | Open | AI-009 (applies once text-processing AI ships) | Injection test set does not alter outputs |
| AI-011 | Data licence may not permit ML training or distribution of derived weights | Before any training run, verify the data licence permits ML training and distribution of derived weights. Model and runtime licences are tracked in AI-013. | P0 | Open | DATA-002 | Written confirmation recorded before any training run |
| AI-012 | Observation and action spaces undefined | [Versioned RL observation and action contract](AI-012_RL_Observation_Actions.md) and shared Python encoder and action adapter. | P0 | In progress | SIM-002 | Golden vectors and runner integration pass locally. The shared implementation is available to training and inference. Trained policy adoption and cross-runtime parity remain open. |

## Register: Backend and operations (BE)

| ID | Problem | Proposed solution | Pri | Status | Depends on | Acceptance criteria |
| --- | --- | --- | --- | --- | --- | --- |
| BE-001 | Auth instability | Separate container, own DB role, small pool, resource limits, no Redis dependency for login. | P0 | Open | BE-007 | Auth p95 meets the agreed latency threshold under a defined concurrent login load while AI and ingestion run |
| BE-002 | Postgres contention | PgBouncer with per-service pools. Move auth to its own instance if load tests show contention. | P1 | Open | BE-001 | Saturation test leaves auth capacity intact |
| BE-003 | Database recovery | Define RPO and RTO, automated backups, WAL archiving, point-in-time recovery, restore tests. | P1 | Open | None | Explicit RPO and RTO values set, and a restore drill meets them |
| BE-004 | Migration failure | Expand-and-contract migrations, tested rollback. | P1 | Open | None | Migration tested on a copy before release |
| BE-005 | Bad deploys | Versioned images, smoke tests, retained previous image, feature flags. | P1 | Open | None | Rollback completes within an agreed recovery window (value set before testing) |
| BE-006 | Excessive database queries | Query timeouts, indexes, pagination, per-service connection limits. | P1 | Open | None | Slow query alerts configured |
| BE-007 | Host resource exhaustion | CPU and memory limits per container, especially AI and ingestion workers. | P0 | Open | None | One worker cannot starve auth |
| BE-008 | Replica reads and lag | Read replicas for non-critical reads only. Security-critical reads go to the primary. Promotion and lag handling documented. | P2 | Open | BE-003 | Failover runbook tested |
| BE-009 | Dependency vulnerabilities | Lockfiles, scanning, controlled patches. | P1 | Open | None | No unresolved critical vulnerabilities at release, exceptions documented |
| BE-010 | Capacity assumptions unproven | Measure with k6 or Locust and fault injection (Toxiproxy) before committing to infrastructure. | P1 | Open | DATA-005 | Measured limits recorded |
| BE-011 | AWS design and cost | Defer until capacity and storage are estimated. | P2 | Open | BE-010 | Cost estimate approved |

## Register: Observability (OBS) and Security (SEC)

| ID | Problem | Proposed solution | Pri | Status | Depends on | Acceptance criteria |
| --- | --- | --- | --- | --- | --- | --- |
| OBS-001 | Blind spots in production | Structured JSON logs, Prometheus, Grafana, Loki from the start. Error tracking tool to be evaluated for cost, hosting and privacy. | P1 | Open | None | Errors, latency, throughput and resource usage visible for every critical service |
| OBS-002 | Monitoring failure takes down the app | Isolate monitoring from request paths. App keeps running if monitoring is down. | P1 | Open | OBS-001 | Monitoring outage test passes |
| OBS-003 | Logging cost and sprawl | Retention limits, rotation, sampling, severity filters. No secrets in logs. | P1 | Open | OBS-001 | Log volume within budget |
| SEC-001 | No threat model | Write threat model. Argon2id, rate limits, CSRF and XSS protection, account enumeration protection, secrets management. | P1 | Open | None (starts before auth implementation) | Threat model reviewed, controls tested |
| SEC-002 | Export authenticity | A client checksum only detects accidental corruption. Exports are labeled non-authoritative. Any ranked result requires a server re-run. | P1 | Open | None | UI states export status clearly |
| SEC-003 | Secrets handling | Secrets manager, no secrets in repo, images or logs. | P1 | In progress | None | Secret scan in CI |

## Register: Product and frontend (PROD)

| ID | Problem | Proposed solution | Pri | Status | Depends on | Acceptance criteria |
| --- | --- | --- | --- | --- | --- | --- |
| PROD-001 | Market scope undecided | Choose US, India or both for the MVP. | P0 | Open | None | Decision recorded in an ADR |
| PROD-002 | Design system and screens | Select template, wireframe the ten screens, dark theme default, accessibility checks. | P1 | Open | None | Wireframes approved |
| PROD-003 | Loading, error and unavailable states | Design every data state explicitly, driven by the data status enum. | P1 | Open | DATA-003 | Every screen handles all states |
| PROD-004 | Misleading performance impressions | Clear educational disclosures at decision and results screens. Show baseline comparisons. Never imply profitability. | P0 | Open | None | Disclosures present on those screens |
| PROD-005 | Exports not authoritative | State it in the UI. Leaderboards need server verification on held-out data. | P2 | Open | SEC-002 | Documented limitation |
| PROD-006 | Blind mode limits | Optional bias reduction only. Never presented as anonymity or licensing cover. | P2 | Open | DATA-002 | Feature copy reviewed |
| PROD-007 | Prosperity-style mode | Later: order-book engine, synthetic products, same strategy interface. | P2 | Open | SIM-004 | Separate design doc |
| PROD-008 | Code layer for strategies | Later: sandboxed Web Worker implementing the strategy interface. | P2 | Open | SIM-004 | Separate design doc |

## Recommended next five design tasks

1. External API research (market, providers, quotas, licensing, batching, fallback compatibility).
2. Market Data Gateway design (request lifecycle, caching, coalescing, failure handling).
3. Trading mathematics (strategies, indicators, fees, timing contract, accounting).
4. Authentication architecture.
5. RL environment specification (observations, actions, reward, training method).

Frontend wireframing can run alongside these.

## Suggested documentation layout

Create files only when their workstream starts. Start with three:

- `docs/01_Product_Requirements.md`
- `docs/02_High_Level_System_Design.md`
- `docs/03_Master_Engineering_Issue_Register.md` (this document)

Add `docs/decisions/` (architecture decision records) next. Add design, research, security and testing documents as each workstream begins.

## Issues added in v1.1

| ID | Problem | Proposed solution | Pri | Status | Depends on | Acceptance criteria |
| --- | --- | --- | --- | --- | --- | --- |
| DATA-012 | Basic resilience is not enough under sustained provider trouble | Advanced hardening: jittered backoff, request priority queues, background refresh budgets, clear degraded-mode behaviour in the UI. | P1 | Open | DATA-005 | Sustained outage test shows no quota breach and labeled degraded output |
| AI-013 | Model and runtime licences unchecked | Before shipping, review the licence of each model, inference runtime and browser library for use and redistribution of weights. | P1 | Open | AI-011 | Licence reviewed and recorded per model and runtime |

## Accepted single points of failure (MVP)

These are accepted for the MVP. Each needs a documented recovery procedure before launch.

| Shared resource | Risk | Mitigation and recovery |
| --- | --- | --- |
| One PostgreSQL instance (auth has its own database, role and pool) | Instance-wide failure, CPU, RAM or disk I/O contention affects auth | Restore runbook (BE-003). Move auth to its own instance if load tests show contention (BE-002). |
| Host CPU, memory and disk | One workload starves others | Container limits (BE-007) and resource alerts |
| Reverse proxy | Outage blocks all traffic | Health check, fast restart, configuration kept in the repository |
| Single host and network | Host loss means full outage | Redeploy runbook. Multi-region is deferred. |

## Numbers to set before testing

We do not need these today, but each must exist before its test is written.

- Auth p95 latency threshold and load profile (concurrent logins, background AI and ingestion load) for BE-001.
- Concurrent request test load for DATA-004.
- RPO and RTO for BE-003.
- Agreed rollback window for BE-005.
- Reference device, dataset size, run-time limit and memory limit for BRW-001.
- Dashboard minimums per critical service for OBS-001.
- Vulnerability severity policy and exception process for BE-009.

## PR-001 review evidence

Status applies to the full register acceptance criterion. The synthetic fixture tests validate specific subchecks.

| ID | Status | Evidence and remaining acceptance work |
| --- | --- | --- |
| DATA-001 | Open | Seeded synthetic adapter in `providers.py`. No real-provider audit, shortlist or quota/coverage verification. |
| DATA-003 | In progress | `test_all_gateway_responses_have_independent_status_fields` validates the four fields on the tested routes and errors. Manual forced-provider-failure probe verified 500 fields. `main.py` omits response-level timestamps and omits source on health and errors. Candle rows contain source and both timestamps. |
| DATA-006 | In progress | `test_candles_stay_within_exchange_calendar` and `test_configurable_calendar_excludes_bars_that_would_overrun_close` validate synthetic fixtures. Official holidays, special sessions, adjustment handling and gap validation remain open. |
| DATA-008 | In progress | `providers.py` advertises exchange, interval, feed type and adjustment capabilities. `main.py` rejects unsupported exchange/interval pairs. No fallback or compatibility test with multiple providers. |
| DATA-009 | In progress | `Candle.source` in `packages/market_data.py` records per-candle provenance. No mixed-source compatibility validation. |
| DATA-011 | In progress | `test_ohlc_sanity_and_integer_prices` validates integer-only OHLC and rejects malformed high and float prices. No outlier or quarantine handling. Invalid IANA timezone strings can pass the candle schema. |
| SIM-007 | In progress | `test_same_seed_gives_identical_http_bytes` validates seeded fixture reproducibility and checks that changing the seed changes candles. No pinned simulation engine, decision replay or canonical financial results. |
| SIM-010 | In progress | `docs/PR-001_Synthetic_Gateway.md` documents v1.0 JSON. `test_checksum_covers_every_candle_and_schema` validates digest generation and volume changes at every candle index. No integrity verifier, byte-size cap, compression contract or cross-client round-trip fixture. |
| SEC-003 | In progress | `.gitignore` and `.dockerignore` exclude .env files. Tracked-file inspection found no credentials. The pytest workflow has no secret-scanning step, and there is no secrets manager integration. |

## Issues discovered in PR-001

| ID | Problem | Proposed solution | Pri | Status | Depends on | Acceptance criteria |
| --- | --- | --- | --- | --- | --- | --- |
| DATA-013 | Gateway status is synthetic-only; real-provider metadata and coverage require explicit validation | Carry origin and coverage from the provider result and validate snapshot and candle metadata consistency | P1 | In progress | DATA-003, DATA-008 | Injected fixtures exercise real, synthetic, partial and unavailable responses and reject contradictory metadata |
| BE-012 | Compose startup and HTTP contract require automated execution evidence | Docker-enabled CI smoke job checks PostgreSQL and Redis readiness and validates gateway response bodies | P1 | In progress | None | CI builds and starts the stack, passes the readiness and HTTP checks, and tears down the stack |

### Gateway and financial verification hardening — 1 January 2027

DATA-009/DATA-011/DATA-013: 14 provider-contract failures reproduced before the
fix. The gateway now rejects incompatible identity, origin/source, adjustment,
inconsistent currency/timezone, invalid candle copies, duplicate/unscheduled and
reversed timestamps, and malformed schedules. Ordered missing coverage remains
partial and uncached. All 55 gateway tests pass. Real provider support and official
calendar/currency/timezone verification remain open; do not close the full issues.

SIM-001/SIM-005/SIM-006/SIM-007/SIM-009 and AI-006: added independent rational
arithmetic properties, generated ledger state-machine and replay tests, future
data isolation, stop trigger checks, recording determinism, invalid AI allocation
and malformed payload fuzzing and inference recovery. Six isolated deliberate
defects were detected by targeted mutation tests. These strengthen existing
evidence without validating RL integration, order reservation or hard inference
deadlines. Full strict local regression: 343 passed, 0 failed. The extended
profile passed 342 before the final golden snapshot vector was added; the fixed
vector passes in the regular suite and is shared by both CI operating systems.

BE-012/SEC-003/BE-009: CI now defines an actual HTTP contract check, OS matrix,
branch coverage reporting, static correctness checks, dependency audit, workflow
lint, redacted secret scan, and scheduled generated/mutation verification. Local
Uvicorn HTTP contract and Compose definition passed; Docker runtime and remote
CI are still unverified. See [backend verification evidence](Backend_Verification.md).

At PR-001 review time, SIM-001 still needed closed-candle visibility. The accounting review below records its subsequent validation. SIM-010 must reject a well-formed digest that fails recomputation. DATA-011 must validate timezone identifiers. DATA-003 must define provenance and timestamp semantics for empty and non-market responses.

## Accounting review evidence · 13 December 2026

Reviewed implementation `05d952c`. The full pytest run passed 96 tests, including 41 portfolio accounting and 18 replay timing cases. The [independent review package](reviews/SIM-005-accounting-review.zip) contains the contracts, patch, tests, verbose output and review request. Independent reviewer sign-off is pending.

| Issue | Evidence against the register criterion | Remaining work |
| --- | --- | --- |
| SIM-001 · Validated | All replay acceptance tests pass through the engine, including closed-prefix visibility, retained history, adjacent and weekend fills, final expiry, and pre-callback input rejection. | Replay relies on verified gateway coverage and the pinned calendar revision. |
| SIM-005 · Validated | Whole-unit buys and sells settle at the next open using integer minor units, aggregate half-even rounding and a fixed fee. `test_reconcile_every_decision_against_trade_log` independently reconstructs equity, cash, holdings and fee totals at every decision from fills and market prices. | The four named invariant checks pass. Independent review of precision and overflow boundaries is pending. |
| SIM-004 · In progress | PR-002 adds the registered lifecycle and standard decision adapter. `test_buy_and_hold_hand_reference_through_engine`, `test_sma_hand_reference_through_engine_and_gap_rejection` and `test_registered_interface_cannot_see_next_candle_and_is_disposed` exercise built-ins and an independent protocol implementation through existing replay. | Rule and RL strategies must run through the same interface. |
| SIM-006 · In progress | Full fills, next-open pricing and fixed fees run in replay. | Basis-point slippage, gap-aware stops and evidence of a shared model in RL training are outstanding. |
| SIM-007 · In progress | Repeating a mixed fixed decision sequence produces identical in-memory outcomes, fills and balances. | Pin engine versions and demonstrate recorded-decision replay against canonical serialized results. |
| SIM-009 · In progress | Both cases of `test_oversell_rejected_before_gross_checks` return `insufficient_holdings` before gross overflow or a positive gross rounding to zero. Cash 898, one unit and cumulative fees 2 survive the rejection. The next close exposes it and a later valid sell fills. | Duplicate IDs currently raise an interface error. Define and test the remaining order limits and their recorded rejection reasons. |

### Accounting review findings · 16 December 2026

Checked the cases in the review package against `7c94c39` and verified the fix in the working tree. The ZIP contains the review request and existing test evidence. External reviewer sign-off remains pending.

| Check | Result | Evidence |
| --- | --- | --- |
| Half-even settlement and marking | Pass | At scale 3 and exponent 2, 1005 for one unit gives 100.5 → 100, and three units give 301.5 → 302. A half-minor positive trade is rejected, a genuine zero-price trade can settle, and a half-minor mark can round to zero. The largest in-range value survives exact intermediate multiplication. `test_buy_at_open`, `test_sell_below_fee_or_settlement_precision`, `test_large_exact_intermediate_at_highest_supported_scale`. |
| Balance reconciliation | Pass | Buying three at 125 with fee 2 from cash 1000 leaves cash 623 and equity 1043 at a mark of 140. Selling three at 140 with fee 2 leaves cash and equity 1041, holdings zero and fees four. `test_reconcile_every_decision_against_trade_log` uses rational arithmetic and checks every close, including rejections and expiry. |
| Rejection precedence | Pass | `test_oversell_rejected_before_gross_checks` confirms both oversells reject at the next open and preserve cash 898, holdings one and fees two. Invalid quantity is recorded at submission. An eligible sale whose proceeds fall short of its fee settles only if cash covers the difference. |
| Overflow atomicity | Pass | `test_individual_settlement_bounds_are_atomic` covers eligible gross, holdings and cumulative fees. Each fails at the next open and preserves, respectively, balances `(MAX, 0, 0)`, `(MAX, MAX, 0)` and `((MAX − 1)/2, 1, (MAX + 1)/2)` in cash, holdings, fees order. Existing cash and marking tests confirm that an earlier or same-open fill survives a failed mark and the close callback is skipped. |
| Immutable rejection history | Found and fixed | Mutating a list after its order was rejected previously changed the quantity visible in retained account views. Unsupported quantity objects now record `None` and retain the same immediate `invalid_quantity` outcome. `test_rejected_order_does_not_retain_mutable_quantity` verifies the history remains stable and no trade posts. |

### PR-002 completion verification · 31 December 2026

The [completion report](PR-002_Strategy_Interface.md) records the reviewed scope
and remaining approval items. Local verification passed all 147 tests, including
47 strategy cases. The existing cash-buffer extension is covered for both
built-ins, gap fills/rejections, configuration bounds, allocation and fee budgets.
The runner now disposes partially initialized strategies; regression cases cover
initialization, observation and decision failures. SIM-002 remains Implemented
unvalidated pending specification review. SIM-004 remains In progress pending
rule and RL integration in their respective workstreams.

### SIM-007 recorded replay verification · 31 December 2026

Added the versioned recording and playback API in `packages/replay_recording.py`.
The 21 recording cases verify JSON round trips, independent hand-calculated
financial results, exact dataset identity, pinned versions, decision timing and
count, changed results, rejection outcomes and early range errors. Full local
regression: **168 passed**; `git diff --check` passed. This validates the current
Python engine criterion. It does not establish browser or cross-runtime parity,
export authenticity, or a persisted session UI.

### SIM-003 rule backend verification · 31 December 2026

Added bounded, immutable version 1.0 JSON specs, price/SMA/scaled-constant
conditions, exact comparisons/crosses, AND entry/exit rules, and predefined
buy-and-hold/SMA templates. Rules use the common lifecycle and generic strategy
adapter without changing replay or accounting semantics. Invalid inputs are
rejected before execution, including forged model copies that might otherwise
coerce booleans to integers during JSON serialization.

Full local regression: **224 passed**, including **56 rule cases**;
`git diff --check` passed. The checked-in JSON example matches the generated
template. SIM-003 remains In progress for the visual builder UI; SIM-004 remains
In progress for RL integration. See the [rule contract](SIM-003_Strategy_Rules.md)
for supported syntax and scope limits.

### SIM-006 execution cost verification · 31 December 2026

Added strict 0–10,000 basis-point account slippage (default zero), adverse
quote rounding, unchanged aggregate half-even gross settlement, and cost-aware
entry sizing shared by named and JSON strategies. New recording schema/engine
versions are `1.1` / `replay-1.1`; old `1.0` zero-slippage recordings still play.
Validation now preserves Python boolean/integer distinctions when revalidating
recording objects copied without validation.

Full local regression: **248 passed**, including **24 execution-cost cases**;
`git diff --check` passed. Independent reference values check cash, holdings,
equity, fees and fills; boundary tests cover atomic rejection and overflow.
SIM-006 remains In progress for gap-aware stops and shared RL training validation.

### SIM-006 stop-market verification · 31 December 2026

Added validated stop prices/scales, next-candle activation, persistent pending
orders, gap/open and intrabar-touch fills, and final expiry. Opening events
precede close-represented intrabar touches; ties use submission order. Existing
slippage, fee, rejection and atomic range rules apply to every triggered order.
No cancellation, OCO, trailing stop, reservation or automatic built-in/JSON
protective-stop controls are implied by this backend.

New recordings pin `1.2` / `replay-1.2`. Legacy market recordings retain their
canonical financial bytes and version-specific restrictions. Full local
regression: **282 passed**, including **34 stop-order cases**;
`git diff --check` passed. Independent legacy expected-result vectors cover both
versions 1.0 and 1.1. SIM-006 remains In progress solely for its outstanding
shared-RL-model criterion; broader strategy controls and pending-order limits
are separate scope. See the [stop contract](SIM-006_Stop_Orders.md).

### Regression hardening evidence - 2 January 2027

Closed five reproducible defects within the current synthetic gateway and
common strategy runner: unfinished-bar completeness, overlapping schedules,
exchange-local date bounds, blank instrument IDs, and allocation-cap bypass.
Regression suites are `tests/test_provider_contract.py` and
`tests/test_strategies.py`; the expanded isolated mutation gate kills all five
new mutations and all six existing ones. Both regular and extended local
suites passed 393 tests; combined statement/branch coverage was 97%.

This strengthens the local evidence for DATA-006, DATA-009, DATA-011, SIM-001
and SIM-004 without closing their broader outstanding acceptance criteria.
Authoritative session metadata, real-provider compatibility, live infrastructure,
and remote workflow verification remain distinct deliverables. See
[Backend_Verification.md](Backend_Verification.md).
