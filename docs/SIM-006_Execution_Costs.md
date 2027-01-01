# SIM-006 — Configurable execution slippage

Status: implemented with local regression evidence. This increment covers
basis-point slippage; [gap-aware stops](SIM-006_Stop_Orders.md) are also implemented.
Shared RL training validation remains open.

## Cost model

`AccountConfig` now accepts `slippage_bps`, a strict integer from 0 to 10,000,
default zero. It is fixed for a run and applies to every booked buy/sell. Existing
positional arguments remain compatible because the new field follows `fee`.

For eligible raw opening price P, expressed at the candle's integer price scale,
and configured basis points b, calculate the execution quote with exact integers:

- Buy: `ceil(P * (10000 + b) / 10000)`.
- Sell: `floor(P * (10000 - b) / 10000)`.

This is a deterministic adverse-cost convention, not an empirical liquidity
model. One quote unit is `10^-price_scale`; it is not a separately configured
exchange tick size. Rounding can make the effective cost larger than the nominal
basis points on coarse price scales. Fills may lie outside the candle OHLC range:
the adjustment represents a modeled execution cost.

The fill's `price` is the adjusted quote at its original scale. Compute gross
once on the aggregate quantity using the existing half-even minor-unit function,
then apply the fixed fee once. Close equity uses the raw market close, so entry
slippage appears immediately in marked equity. Cumulative `fees` contains fixed
fees only; slippage is embedded in fill prices and gross, not charged twice.

The quantity remains fixed after submission. Oversells retain their existing
rejection precedence. Adjusted prices or gross beyond the portable bound produce
an atomic `range_error`; insufficient cash changes no balances and charges no
fee. A positive raw price whose adjusted gross is zero is rejected as
`below_minor_unit`. This includes a positive-price sale with 10,000 bps slippage.
A genuine zero-price quote retains the existing zero-price behavior.

## Strategy sizing

The common strategy runner applies the same buy-price adjustment to the latest
visible close before finding an affordable whole-unit quantity. Allocation,
cash buffer, fee and aggregate rounding remain part of that budget. Unrepresentable
adjusted close prices submit no entry. Next-open gaps can still cause rejection;
orders are not resized, partially filled or retried by the ledger.

Both registered built-ins and JSON rule strategies share this path. Slippage is
an account/run setting, not a rule predicate or strategy-specific cost.

## Recordings and compatibility

Recordings pin the cost configuration in the [versioned replay format](SIM-007_Recorded_Replay.md).
Playback checks canonical financial results with the same model. Schema `1.0` /
engine `replay-1.0` recordings remain readable with zero slippage; an absent
slippage field defaults to zero. Version pairs must match and legacy recordings
cannot claim nonzero slippage. Unknown versions fail validation.
Schema `1.1` / engine `replay-1.1` market recordings also remain readable with
their configured slippage. Stop orders require version `1.2`.

## Hand reference and validation

At scale/exponent 2, cash 10,000, fee 2, and 25 bps:

| Event | Raw price | Fill price | Quantity | Gross | Cash | Holdings | Fees |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Buy | 1,000 | 1,003 | 2 | 2,006 | 7,992 | 2 | 2 |
| Sell | 1,100 | 1,097 | 2 | 2,194 | 10,184 | 0 | 4 |

The buy close at raw 1,000 marks equity to 9,992. The zero-slippage reference
ends at 10,196; the 12-unit difference is the modeled execution cost across both
trades. `tests/test_execution_costs.py` checks these independent values along
with quote rounding, aggregate settlement, invalid settings, rejection atomicity,
sizing parity, recording round trips, and legacy compatibility.

Stop-order semantics are covered by the linked stop contract and tests. RL
training parity remains necessary before SIM-006 can be marked validated.
