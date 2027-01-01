# AI-012 — RL observation and action contract v1.0

`montroy-rl/1.0` defines an observation encoder and action adapter for one
instrument in the long-only historical replay engine. The encoder and adapter
use this contract in both training and inference. Implementation parity is
tracked by AI-002. Reward, dataset split, model choice and training are separate
decisions. The [golden vectors](examples/rl-observation-actions-v1.json) use
synthetic data and are usable without a trained model.

## Shared Python implementation

Use `packages.rl_policy.encode_observation(observation, config)` to obtain the
exact feature integers, the float32 model row, and the action mask.
`adapt_action(observation, config, index)` converts the selected policy index
to the standard decision. The training side can use these functions for feature
and action handling without reimplementing the contract.

For replay, pass `RLStrategy(policy, timeout_seconds=...)` to
`run_strategy_instance(snapshot, strategy, config, account=account)`. The policy
receives the six float32 values and the three Boolean mask entries as two tuples.
It returns a strict integer action index. Add a batch dimension when passing the
row to a model expecting shape `[1, 6]`. The strategy skips the policy on unready
rows and shares AI-006's isolated inference option, including its requirement
for a spawn-compatible callable. The common runner remains responsible for
sizing and settlement.

`tests/test_rl_policy.py` runs the golden fixture against this implementation and
the actual replay ledger, and checks future-bar isolation and worker integration.
Cross-runtime conformance still requires the same vectors in the other runtime.

## Decision boundary

At the end of a successfully marked candle, use the immutable `Observation`
from the [timing contract](SIM-001_Timing_Contract.md). Inputs are the last two
closed candles in the supplied prefix and the post-settlement cash, whole-unit
holdings and equity from that same close. Keep instrument, UTC decision
timestamp, and pinned run configuration in the adapter. Model inputs are only
the ordered feature vector and action mask below. In particular, the following
open, full-dataset statistics, timestamp/provenance metadata, future outcomes and
wall clock are excluded. Use the previous supplied candle across valid session
gaps. Missing required bars stop replay under the existing coverage rules.

A row is ready only when the prefix has at least two candles, the previous close
and current open and close are positive, and marked equity is positive. Otherwise
skip inference, expose no feature vector and mask all actions except HOLD. The
adapter emits HOLD with reason `rl_not_ready`. A warm-up row cannot produce a
discretionary order during training either. No padding, imputation or learned
scaler is used. The encoder accepts only valid replay observations. Unusable
snapshots and marking failures can stop the engine before any encoder call.

## Features and numerical representation

Let `P` be previous close, and `O`, `H`, `L`, `C` the current open, high, low and
close. Convert each candle's integer quote to its exact rational major-unit
value using its own `price_scale`. `K` is cash, `E` is marked equity, and `Q` is
whole-unit holdings. `K` and `E` are in the same account minor units. Assume
nonnegative ledger balances and `K <= E` under the existing accounting contract.

| Index | Feature | Exact rational input |
| --- | --- | --- |
| 0 | Close return | `(C - P) / P` |
| 1 | Candle body return | `(C - O) / O` |
| 2 | Candle range | `(H - L) / C` |
| 3 | Cash share of equity | `K / E` |
| 4 | Marked position share of equity | `(E - K) / E` |
| 5 | Long position flag | `1` if `Q > 0`, otherwise `0` |

For each input, clip the rational to `[-1, 1]`, multiply by `1_000_000`, then
round to nearest integer with ties to even. Use exact integer intermediates
(unbounded Python integers or TypeScript `bigint`). The result is a vector of six
signed integers in `[-1_000_000, 1_000_000]`. Round shares independently. The
position flag stays on even when the marked position value rounds to zero.

For model consumption, divide each integer by `1_000_000` in binary64, then round
to float32 using round-to-nearest ties-to-even. Use a fixed input ordering and
shape `[1, 6]` for a single row. Compare the integer features exactly in parity
tests, then compare float32 bit patterns, including positive zero. Model scores
across runtimes are a separate parity check under AI-005.

## Actions and adapter

The action mask is a three-element boolean array in this order. A false entry
disables that action for the current row. The mask and mappings below are shared
by training and inference.

| Index | Action | Enabled when ready | Effect through the strategy runner |
| --- | --- | --- | --- |
| 0 | HOLD | Always | Submit no order |
| 1 | BUY | Flat and configured allocation is positive | Size a whole-unit market buy against the configured allocation |
| 2 | SELL | Holdings are positive | Submit a market sale of all holdings |

The mask expresses position eligibility only. An enabled BUY can still size to
zero, and enabled orders can still be rejected by the ledger. No shorting,
pyramiding, stop creation or raw quantity output is available in the policy's
action space. Order sizing does not clip quantities to risk caps. The same
[risk limits](SIM-009_Risk_Controls.md) apply to policy and baseline orders and
can reject a full-position SELL if the order cap is lower than current holdings.

The policy supplies a strict integer index, excluding booleans, strings and
fractions. A valid, enabled index becomes a standard `Decision` with the matching
action, run instrument, fixed configured integer allocation percent, exact close
timestamp and reason `rl_policy`. A disabled index or invalid policy output
becomes HOLD with reason `invalid_model_output`. If the policy produces three
scores, that policy's output decoder must validate finite scores, apply the mask
before selection and produce an enabled index. A deterministic cross-device
score tie and tolerance policy is tracked separately in AI-005. Inference
exceptions and optional isolated deadlines follow [AI-006](AI-006_Model_Decisions.md).
An inference deadline produces `model_inference_timeout` on the timed path.

The runner sizes BUY at the current close with the existing cost-aware formula.
Take `floor(E × allocation_percent / 100)`, cap by cash, then apply the cash buffer
with integer floor. Apply buy-side slippage to the current close quote. Choose the
largest portable whole quantity whose aggregate half-even gross plus the fixed
fee fits that budget. Submit nothing if the adjusted quote is outside the
positive portable range, no positive quantity fits, or its gross rounds to zero.
SELL uses the existing full-position sizing. Settlement is at the next eligible
open with the original quantity, the same slippage/fees and shared ledger
checks. A gap can reject the order. A final valid pending order expires normally.
Call the runner or reuse its actual execution boundary in training, so that every
position, fee, rejection and expiry has identical semantics.

## Conformance

Pin `montroy-rl/1.0`, engine/recording version, snapshot identity, interval and
the full strategy/account configuration with training and inference artifacts.
Changes to field order, scaling, mask, ID mapping or transition semantics require
a new contract version. To validate an implementation against the golden file,
treat each observation vector as a closed prefix with the stated account view,
check `ready`, feature integers and each mask exactly, and compare each listed
action's effective action and reason. Then run the execution vectors against the
shared replay engine and compare quantities, terminal outcomes and balances.
For future-data isolation, mutate or append candles outside a prefix and require
the encoded row and mask for that prefix to stay identical. Validate the same
fixture in both target runtimes before claiming AI-002 parity.
