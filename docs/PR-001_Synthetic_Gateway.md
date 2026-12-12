# PR-001 synthetic gateway

The FastAPI entry point and provider adapter live in `services/market_gateway`. Shared Pydantic contracts and snapshot serialization live in `packages`. Compose builds the gateway using the Dockerfile in `infrastructure`.

The gateway exposes `GET /health`, `GET /capabilities`, and `GET /snapshots`. The capability response lists supported intervals, adjustment modes and feed types per exchange. Snapshots take `instrument_id`, `exchange`, `interval`, `start`, `end`, and an optional unsigned 32-bit `seed` that defaults to zero. Dates are inclusive exchange-local dates, with a 31-day per-request cap.

- Example sessions use XNYS with USD and America/New_York, and XNSE with INR and Asia/Kolkata. Both use weekdays and explicit sample holiday fixtures. The adapter accepts an injected calendar mapping.
- UTC market timestamps mark candle opens. Synthetic retrieval timestamps use the close of each bar as a reproducible fixture timestamp. A bar is emitted only when the full interval fits in the session.
- Prices are integers. A value of 1050 at scale 2 means 10.50 in the stated currency. Volume is a nonnegative integer.
- Fixed seed, instrument, exchange, interval, date range, calendar and time-zone rules produce identical candle bytes. Generation derives each bar from its timestamp and seed without shared random state.
- Responses carry `freshness`, `completeness`, `origin` and `availability` at the top level. A range with zero scheduled candles has complete coverage and unavailable data. Its snapshot contains an empty candle list.
- The snapshot checksum is lowercase SHA-256 over the UTF-8 JSON payload with `checksum` omitted. Canonical JSON uses recursively sorted keys, ASCII escapes, compact separators, and the original candle order.

## Open design questions

- TODO PROD-001 / DATA-001. Confirm the MVP market, provider, feed and upstream limits.
- TODO DATA-002. Verify intended uses before introducing real data and implement per-use permissions.
- TODO DATA-006. Choose authoritative calendars and validate holidays, special sessions, time zones and adjustments. The sample calendars are for synthetic data.
- TODO DATA-008. Define compatibility and fallback policy before adding providers.
- TODO SIM-010. Validate the snapshot format, precision, compression and production size limits with consumers. The v1.0 JSON and 31-day cap are local foundation conventions.
- TODO BE-001 / SEC-001. Review service roles, authentication and deployment boundaries before using the database outside this local scaffold.
