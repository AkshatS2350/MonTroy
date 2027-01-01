# SIM-007 — Recorded-decision replay

Status: Python implementation verified locally. Cross-client compatibility and
external review are not yet established.

## Contract

`packages.replay_recording.record_replay(snapshot, decide, account=account)` wraps
the existing replay callback. It records the submitted order or explicit no-order
decision at every successful close, including invalid quantities that the ledger
rejects. This captures execution inputs, rather than strategy intent or internal
state. Playback never loads a strategy or invokes its code.

The immutable `ReplayRecording` writes schema version `1.3`, engine version
`replay-1.3`, exact snapshot checksum, validated account configuration (including
slippage basis points and optional risk limits), timestamped
steps, and a canonical financial result string. Serialize with
`recording.model_dump_json()`; restore with
`ReplayRecording.model_validate_json(text)`. Nonfinite floating-point quantities
are not supported by the JSON recording contract. Finite invalid quantities
retain their types and recorded rejection outcomes.

`replay_recording(snapshot, recording)` revalidates both objects, recomputes the
snapshot checksum, requires its exact match, runs the saved orders through the
existing ledger and checks the canonical result. Unsupported versions, unknown
fields, out-of-order timestamps, missing steps, unused steps and changed financial
results raise `ValueError` (including Pydantic validation errors). No partial result
is returned on verification failure. A range error is a reproducible engine result,
not a recording validation failure.

## Financial comparison

`canonical_result(result)` serializes status, balances, equity, cumulative fees,
ordered fills and outcomes, error phase and error time. Integer monetary values
remain integers; event timestamps normalize to UTC. Dictionary keys are sorted
and JSON whitespace is fixed. No export timestamp, host identity, duration or
hardware metadata enters the result.

The snapshot checksum deliberately identifies the complete source artifact,
including its provenance and pinned calendar revision. A newly fetched artifact
with different retrieval metadata requires a new recording even if prices match.
This is stricter than financial-result equality.

Engine version `replay-1.3` identifies the current risk controls, stop eligibility, settlement, slippage,
rounding and canonicalization semantics. A change to any of those semantics must increment the
version and retain the old implementation if old recordings need continued support.
Legacy schema `1.0` / engine `replay-1.0` recordings remain supported only with
zero slippage, including when the original account has no slippage field.
Version `1.1` / `replay-1.1` also remains supported for market orders with slippage.
Stops require version `1.2` or later. Risk limits and recorded duplicate-ID
rejections require `1.3`. Unused stop fields are omitted from market-order
canonical results to preserve legacy financial bytes.
Schema/engine version pairs must match. Unsupported recordings fail closed;
this implementation does not migrate them. See the
[execution cost contract](SIM-006_Execution_Costs.md) for pricing conventions.

The comparison is a reproducibility check, not an authenticity guarantee. The
recording contains its own expected result; exports remain non-authoritative.

## Example

```python
from packages.replay_recording import ReplayRecording, record_replay, replay_recording

# snapshot, decide and account are the existing replay inputs.
recording = record_replay(snapshot, decide, account=account)
text = recording.model_dump_json()
restored = ReplayRecording.model_validate_json(text)
result = replay_recording(snapshot, restored)
```

## Verification

`tests/test_replay_recording.py` checks a manually calculated buy/sell sequence:
starting cash 100, buying two at 12 with fee 1 leaves 75; selling two at 11 with
fee 1 leaves 96, holdings zero and fees two. A final order expires. Independent
checks cover changed orders/accounts/results, strict version checks, snapshot
verification, missing/extra/mistimed steps, invalid and unaffordable quantities,
unusable datasets, and early settlement/marking overflow.

Rule/RL training, browser playback, strategy-name metadata and persistence UI are
separate workstreams. Saved execution orders do not require RNG replay because
playback does not rerun the original decision source.
