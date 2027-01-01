# MonTroy Backend

This foundation provides a FastAPI gateway for versioned synthetic candle snapshots, a single-instrument simulation and accounting engine, strategy rules and recorded replay, alongside local PostgreSQL and Redis containers. Real-provider, multi-instrument, browser and trained-RL integration remain separate workstreams.

## Run

```powershell
docker compose up --build
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/capabilities
Invoke-RestMethod 'http://127.0.0.1:8000/snapshots?instrument_id=DEMO&exchange=XNYS&interval=15m&start=2026-01-02&end=2026-01-02&seed=42'
```

Use `docker compose down` to stop the services. PostgreSQL and Redis are local scaffolding on an internal Docker network. PostgreSQL uses trust authentication on that network. The gateway is independent of both.

If port 8000 is already in use, set `$env:MARKET_GATEWAY_PORT = '8001'` before starting Compose and use port 8001 in the URLs. Remove the override with `Remove-Item Env:MARKET_GATEWAY_PORT`.

## Run locally or test

Use Python 3.14.

```powershell
python -m pip install -r requirements-test.txt
python -m pytest -q
python -m uvicorn services.market_gateway.main:app
```

If Compose is already serving the gateway on port 8000, use that instance or start a separate instance with `python -m uvicorn services.market_gateway.main:app --port 8001`. Run the HTTP requests from a second terminal while the server is running.

See [Synthetic gateway contracts](docs/PR-001_Synthetic_Gateway.md) for API conventions, reproducibility, and tracked design questions.
See the [fix log](docs/Fix_Log.md) for known errors and verified fixes.
See the [PR-002 completion report](docs/PR-002_Strategy_Interface.md) for strategy interface scope, verification, and open review items.
See [Recorded-decision replay](docs/SIM-007_Recorded_Replay.md) for saving and verifying execution results without rerunning a strategy.
See [JSON strategy rules](docs/SIM-003_Strategy_Rules.md) for validated price/SMA rules and predefined strategy templates.
Open [the rule builder](http://127.0.0.1:8000/rule-builder) while the gateway is running to build, validate and download a strategy.
See the [RL observation and action contract](docs/AI-012_RL_Observation_Actions.md) for the versioned feature vector, action mask and conformance fixtures.
See [Execution costs](docs/SIM-006_Execution_Costs.md) for configurable basis-point slippage, sizing, and recording compatibility.
See [Stop-market orders](docs/SIM-006_Stop_Orders.md) for gap-aware triggers, event ordering, and pending-order expiry.
See [Safe model decisions](docs/AI-006_Model_Decisions.md) for validated inference output and HOLD fallback behavior.

## Backend verification

The default suite includes deterministic Hypothesis property/state-machine tests,
provider contract regression tests, replay metamorphic tests and AI-output fuzzing.

```powershell
python -m pip install -r requirements-test.txt
python -m pytest -q --strict-config --strict-markers
python -m scripts.check_financial_mutations
```

Install `requirements-quality.txt` to measure branch coverage and run local
quality checks. CI runs Python tests on Linux and Windows, checks dependencies,
workflow/secret scanning and the Compose HTTP contract; its scheduled/manual job
uses extended generated tests and targeted mutations. See the [verification
design](docs/Backend_Verification.md) for the current baseline and limitations,
and the [MonTroy backend skill](docs/skills/montroy-backend/SKILL.md) for an
importable skill document with engineering workflows and relevant skill references.
