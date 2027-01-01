# Fix log

Record each issue here with its symptom, diagnosis, applied change, and verification. Use the maintenance chat for future fixes and share this file when handing off.

## 2026-12-12 — Windows gateway fails to bind to port 8000

- **Symptom** — Uvicorn completes application startup, then exits with WinError 10048 while binding to `127.0.0.1:8000`.
- **Diagnosis** — The bind address was already in use when the error occurred. No listener remained visible on port 8000 during the later check, so the original process could not be identified.
- **Fix** — Use the existing gateway if it is already serving requests. For a second local instance, run `python -m uvicorn services.market_gateway.main:app --port 8001`. To move Compose to port 8001, set `$env:MARKET_GATEWAY_PORT = '8001'` before starting it. Update client URLs to match the chosen port.
- **Files** — `compose.yaml` now accepts a host-port override. `README.md` documents both commands.
- **Verification** — Uvicorn served `/health` and a 26-candle synthetic snapshot on port 8001. All 14 pytest tests passed. Compose resolved port 8000 by default and port 8001 with the override, with the container port staying at 8000.

## 2026-12-12 — Docker engine access blocks the Compose smoke test

- **Symptom** — `docker info` returned permission denied on the Docker Desktop Linux engine pipe from this session.
- **Status** — Compose configuration checks passed. Container startup still needs verification from a Docker-enabled session or CI runner.

## 2026-12-12 — GitHub Actions cannot reach gateway health endpoint

- **Symptom** — Compose starts successfully in GitHub Actions, but the host request to `127.0.0.1:8000/health` fails with curl error 56, “Connection reset by peer.”
- **Diagnosis** — The prior network and package explanations were unverified. In the latest CI log, the health request ran immediately after `docker compose up -d`, and the gateway had not emitted startup logs. This is consistent with the container still starting.
- **Fix** — CI now uses `docker compose up --build --wait --wait-timeout 120`, which waits for the configured service health checks before making host HTTP requests.
- **Verification** — Pending the next pushed GitHub Actions run.

## 2027-01-02 - Gateway completeness, request validation and allocation cap

- **Defects** - Unfinished candles masqueraded as complete data; overlapping schedules and out-of-range exchange-local candles were accepted; whitespace-only instruments passed validation; custom strategy decisions could exceed the configured allocation.
- **Fix** - Filter unfinished bars before computing complete coverage, reject overlapping and out-of-date data with uncacheable HTTP 502, validate nonblank instrument IDs with HTTP 422, and enforce the allocation cap in the shared runner. Schedule ordering and coverage comparisons use UTC instants.
- **Regression verification** - 17 new permanent cases; 11 failed before the fixes; full regular and extended suites both passed all 393 tests. Combined statement/branch coverage is 97%. The isolated mutation gate killed all 11 controlled defects, including all five new regressions. Critical Ruff checks passed.
- **Remaining scope** - Official calendar and real provider metadata validation, remote CI, and container startup are not established by these local synthetic tests. See [Backend_Verification.md](Backend_Verification.md).
