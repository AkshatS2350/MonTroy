# AI-006 — Safe model-decision adapter

Status: malformed-output and inference-error handling implemented. Hard timeout
enforcement and integration with a trained RL model remain open.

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

HOLD submits no new order. Existing pending orders in the underlying replay can
still settle; fallback does not cancel orders or guarantee unchanged marked
equity. This adapter does not enforce a wall-clock deadline, isolate untrusted
model code or stop a hung provider. A runtime boundary must provide hard timeout
enforcement before the full AI-006 criterion is considered validated.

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

Validation: 31 focused cases cover accepted output formats, independent buy/sell
balances and fees, malformed output, allocation bounds, stale/naive timestamps,
exception redaction and recovery, closed-prefix visibility, lifecycle cleanup,
and forged model copies. Full local regression: **313 tests passed**;
`git diff --check` passed. Engine settlement semantics and recording versions are
unchanged by this adapter.
