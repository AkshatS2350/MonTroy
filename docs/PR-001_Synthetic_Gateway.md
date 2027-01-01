# PR-001 synthetic gateway

The FastAPI entry point and provider adapter live in `services/market_gateway`. Shared Pydantic contracts and snapshot serialization live in `packages`. Compose builds the gateway using the Dockerfile in `infrastructure`.

The gateway exposes `GET /health`, `GET /capabilities`, and `GET /snapshots`. The capability response lists supported intervals, adjustment modes and feed types per exchange. Snapshots take `instrument_id`, `exchange`, `interval`, `start`, `end`, and an optional unsigned 32-bit `seed` that defaults to zero. Dates are inclusive exchange-local dates, with a 31-day per-request cap.

- Example sessions use XNYS with USD and America/New_York, and XNSE with INR and Asia/Kolkata. Both use weekdays and explicit sample holiday fixtures. The adapter accepts an injected calendar mapping.
- UTC market timestamps mark candle opens. Synthetic retrieval timestamps use the close of each bar as a reproducible fixture timestamp. A bar is emitted only when the full interval fits in the session.
- Prices are integers. A value of 1050 at scale 2 means 10.50 in the stated currency. Volume is a nonnegative integer.
- Fixed seed, instrument, exchange, interval, date range, calendar and time-zone rules produce identical candle bytes. Generation derives each bar from its timestamp and seed without shared random state.
- Responses carry `freshness`, `completeness`, `origin` and `availability` at the top level. A range with zero scheduled candles has complete coverage and unavailable data. Its snapshot contains an empty candle list.
- Responses also carry `source`, `market_timestamp` and `retrieved_at`. For a nonempty snapshot, the timestamps are the latest corresponding candle values. Health, capabilities and errors use a null market timestamp and the UTC time the reply was generated. A snapshot with zero candles uses null for both timestamps.
- The snapshot checksum is lowercase SHA-256 over the UTF-8 JSON payload with `checksum` omitted. Canonical JSON uses recursively sorted keys, ASCII escapes, compact separators, and the original candle order.
- Snapshot validation recomputes the checksum, including response provenance. Earlier snapshots without response-level timestamps must be regenerated. Candle validation checks exchange timezone identifiers against the IANA timezone database.

## Empty-snapshot digest contract (DATA-003, DATA-006, SIM-007, SIM-010)

Confirmed-empty snapshots have identical bodies and digests when the **normalized request, provider, calendar rules, and snapshot schema** are identical.

1. The `request` object contains `instrument_id`, `exchange`, `interval`, inclusive exchange-local `start` and `end`, and the effective `seed`. Omitted seed and explicit seed `0` are equivalent. `provider_id` identifies the adapter independently of the display source. `calendar_revision` is a SHA-256 digest of the calendar configuration, including the bundled IANA timezone database version used to resolve sessions.
2. A successfully resolved range with zero scheduled bars has `candles: []`, `completeness: complete`, and `availability: unavailable`. Keep `source` and both timestamp keys present. Set `market_timestamp` and `retrieved_at` to `null` because no candle exists or was retrieved. Use the HTTP `Date` header for response time. Health and error responses keep their current timestamp behavior.
3. Snapshot schema `1.1` adds the identity fields and nullable retrieval time. Candle schema remains `1.0`. Regenerate earlier snapshots to use the new schema. SHA-256 covers the entire canonical snapshot body with only `checksum` omitted. HTTP headers stay outside it.
4. The gateway compares returned candle timestamps with the schedule. Missing bars produce a snapshot marked `partial` and `Cache-Control: no-store`, even when every scheduled bar is missing. Duplicate or unscheduled bars produce a 502. Provider exceptions remain errors with no snapshot body and `Cache-Control: no-store`.

| Area | Effect |
|---|---|
| Caching | A cache can reuse the result for an identical normalized request under the same provider, calendar revision and schema. Changing the calendar revision selects a new cache key. Transient failures must never populate the cache for confirmed empty ranges. |
| Storage | Content-addressed storage can keep one object per digest for repeat requests. The request and calendar revision keep unrelated empty ranges distinguishable. Keep access timestamps in storage metadata or logs. |
| Replay | An exported digest identifies one specific request and calendar revision even when there are no bars. Replay verification can resolve that digest and report that there is no market data to run. Serving or replaying the artifact later leaves its identity intact. |

### Acceptance tests

- Reissue the same empty-range request at two controlled wall-clock times. Require identical canonical bodies and digests, with null market and retrieval timestamps. Verify the HTTP response date separately.
- Compare omitted seed with explicit seed `0`. Require matching digests. Change each normalized request field in a fixture where both requests remain empty. Require a different digest for each change. Repeat for a different provider identity and a calendar revision that still yields no bars.
- Round-trip a valid empty snapshot through the reader. Alter its request, calendar revision or statuses while keeping the old checksum and verify that validation rejects it.
- Simulate a provider failure and a scheduled session with missing bars. Verify that neither produces a cacheable complete-empty snapshot. When caching is introduced, use a provider call counter to verify reuse for identical requests and a miss after a calendar revision change.
- Replay the verified empty artifact and require an explicit no-market-data result and zero strategy decisions or fills when the simulator is available.

## Provider integrity boundary (DATA-009, DATA-011, DATA-013)

The current gateway accepts only synthetic candle origin. It validates the
provider's schedule before fetching candles, requires aware, strictly ordered
unique and non-overlapping schedule timestamps (compared as UTC instants), and revalidates each returned candle (including
unvalidated model copies). Candle instrument, exchange, interval, advertised
source and adjustment must match the request/capabilities; currency and timezone
must be consistent across the dataset. Every returned candle must open within the
inclusive requested dates in its exchange timezone. Blank or whitespace-only
instrument identifiers are invalid requests (HTTP 422). Out-of-order, duplicate, unscheduled,
malformed or contradictory data is rejected with HTTP 502 and `no-store`; valid
ordered partial coverage remains explicitly partial and uncacheable. A candle
retrieved before its interval end is excluded from the snapshot and cannot count
toward complete coverage; if all scheduled candles are unfinished, the result
is partial and unavailable, not confirmed-empty complete coverage. A real
provider must define authoritative origin, currency/timezone and coverage metadata
before enablement; consistency within a dataset does not independently establish
official exchange metadata. This is not a mixed-source fallback implementation.

## Open design questions

- TODO PROD-001 / DATA-001. Confirm the MVP market, provider, feed and upstream limits.
- TODO DATA-002. Verify intended uses before introducing real data and implement per-use permissions.
- TODO DATA-006. Choose authoritative calendars and validate holidays, special sessions, time zones and adjustments. The sample calendars are for synthetic data.
- TODO DATA-008. Define compatibility and fallback policy before adding providers.
- TODO SIM-010. Validate the snapshot format, precision, compression and production size limits with consumers. The v1.1 snapshot JSON and 31-day cap are local foundation conventions.
- TODO BE-001 / SEC-001. Review service roles, authentication and deployment boundaries before using the database outside this local scaffold.
