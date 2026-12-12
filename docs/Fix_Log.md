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
- **Diagnosis** — The gateway container exited during startup. Its Docker image copied `services/market_gateway` but omitted the parent `services` package directory. The app imports `services.market_gateway.providers`, so the container could not reliably import the application package.
- **Fix** — The Dockerfile now copies the complete `services` directory into the image, preserving the Python package layout.
- **Verification** — Pending a pushed GitHub Actions run. Compose configuration and pytest checks are run locally, but this session has no Docker engine access to build or start the image.
