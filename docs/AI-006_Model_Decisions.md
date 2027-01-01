# AI-006 — Safe model-decision adapter

The adapter validates model output and supports an opt-in process deadline.
Integration with a trained RL model remains open.

`packages.model_strategy.ModelStrategy(infer)` implements the existing strategy
lifecycle and runs through `run_strategy_instance`. The caller owns the synchronous
inference callable and any model resources. No model, runtime or dependency is
downloaded or trained by this feature.

Inference receives the immutable `Observation` containing only the closed candle
prefix, decision timestamp and frozen account view. It returns a dictionary,
JSON string/bytes, or `ModelDecision`. Required fields are `action` (BUY/SELL/HOLD),
`instrument_id`, integer `allocation_percent`, nonblank `reason` (at most 256
characters), and an aware `decision_timestamp`.

The instrument and timestamp must match the current observation/configuration.
Allocation must be 0–100 and cannot exceed the run's configured allocation.
Unknown fields, unsupported actions, boolean/fractional integer values, missing
fields, naive timestamps and malformed roots are rejected. JSON is capped at
65,536 UTF-8 bytes. Direct model objects are revalidated in Python mode to retain
boolean/integer distinctions even after unvalidated copies.

Malformed output and ordinary inference exceptions produce a standard HOLD
decision with reason `invalid_model_output`. Provider diagnostics and raw invalid
output are not exported in fallback reasons. Each later close can try inference
again. Valid BUY/SELL decisions retain the common fee, slippage, cash-buffer,
whole-unit sizing and ledger checks; the model cannot submit raw quantities or
override execution prices. Reset/disposal clear observations and run state;
they do not release caller-owned model resources.

HOLD submits no new order. Previously submitted orders can still settle, and
marked equity continues to reflect market prices.

## Inference deadlines

Use `ModelStrategy(infer, timeout_seconds=3)` to start an isolated process for
each close. The budget accepts positive finite seconds up to 86,400. The timer
starts before process launch, and the worker must finish within the remaining
budget. On expiry, the parent terminates and reaps the worker and returns HOLD
with reason `model_inference_timeout`. Later closes start fresh workers. Process
cleanup can add up to two one-second join intervals after the budget. If the OS
does not stop the worker after termination and kill attempts, replay raises a
runtime error. Synchronous process launch and input serialization add overhead
that Python cannot interrupt in the calling thread. Select the budget with
worker startup and model initialization costs in mind.

Only bounded, schema-validated JSON returns from the worker. The parent checks
it again against the current observation and allocation. Worker crashes, startup
errors and malformed output use `invalid_model_output`. The entry point must be
importable under Python multiprocessing `spawn`; use a module-level function or
picklable callable and protect script startup with `if __name__ == "__main__":`.
Each call starts with fresh state. The worker runs caller-trusted code with the
current user's permissions. Providers should avoid external side effects and
child processes because terminating the worker cannot undo those operations.

Omit `timeout_seconds` to keep the in-process path for existing providers.

```python
from packages.model_strategy import ModelStrategy
from packages.strategy_runner import run_strategy_instance

def infer(state):
    return {
        "action": "HOLD",
        "instrument_id": "DEMO",
        "allocation_percent": 50,
        "reason": "policy_hold",
        "decision_timestamp": state.decision_timestamp.isoformat(),
    }

result = run_strategy_instance(snapshot, ModelStrategy(infer), config, account=account)
```

Tests cover accepted output formats, ledger effects, malformed decisions,
allocation and timestamp bounds, redacted provider errors, and lifecycle cleanup.
The deadline test starts a provider that stalls for 30 seconds, verifies timeout
HOLD and worker cleanup, then checks that a valid decision at a later close fills.
