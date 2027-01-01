# Trading strategy mathematics

Status: DRAFT

Register IDs: SIM-002, SIM-004. Timing is governed by
[SIM-001](../SIM-001_Timing_Contract.md); settlement and monetary rounding by
[SIM-005](../SIM-005_Portfolio_Accounting.md). These are proposed strategy
conventions with executable reference examples, pending specification review.

## Inputs and interface

Each run has one instrument, one account, and a validated `StrategyConfig`:
`instrument_id`, integer `allocation_percent` (default 100, inclusive 0–100),
integer `cash_buffer_percent` (default 2, inclusive 0–20),
and positive integer SMA periods `fast=10`, `slow=30`, with fast < slow.
Booleans, fractional periods, fractional allocations, blank instruments and
invalid ranges are rejected with ValueError. Period fields are validated even
for buy-and-hold, which does not use them.

Lifecycle: `initialize(config)`, then `observe(state)` and `decide()` at each
successful candle close, then `dispose()` on completion or failure.
Initialization failure also invokes `dispose()`; registered implementations must
support cleanup of partially initialized state. `reset()`
clears observations and strategy state while retaining configuration; it permits
a fresh run. `dispose()` also releases configuration and requires reinitialization.
`observe` replaces the current observation; callers invoke decide once per close.
State contains only the immutable closed prefix, close timestamp and frozen
ledger account view. No strategy receives the snapshot or future candles.

The immutable decision contains `action` (BUY/SELL/HOLD), `instrument_id`,
`allocation_percent`, nonempty `reason`, and `decision_timestamp` (UTC close).
BUY uses allocation as an entry budget; SELL closes all holdings. HOLD has no
order. Built-in strategies carry the configured allocation on every decision,
including exits. Custom strategies and model adapters may choose a smaller
allocation, but the common runner rejects decisions outside the inclusive range
from 0 to the configured allocation. The allocation is a close-time entry budget,
not a guarantee of realized next-open exposure.
Strategies register as `buy_and_hold` and `sma_crossover`. The composition root
imports `packages.strategies` to register them, then calls `run_strategy` by name.
Replay and the runner do not import concrete strategies. Custom implementations
may register against the same protocol; rule and RL implementations remain future work.

## Sizing and execution

Let E be close-marked equity, C available cash, a allocation percent, and F the
ledger fixed fee, all monetary values in existing integer minor units.
Let b be cash_buffer_percent. First compute B0 = min(C, floor(E × a / 100)).
The entry budget is B = floor(B0 × (100 − b) / 100), including the fee.
The buffer reserves a fraction of the allocation budget for next-open price
gaps. All budget operations use integers; b=0 restores the original budget.
It affects BUY sizing for both strategies; SELL quantity and ledger/fill rules
remain unchanged. A gap can consume the reserve. The buffer reduces rejection
risk but does not guarantee fills: sufficiently large gaps still produce the
ledger's recorded `insufficient_cash` outcome. Whole-unit rounding and unused
cash mean a gap just above b need not cause rejection.
Apply the account's configured buy-side slippage to the last visible close,
using the [execution cost convention](../SIM-006_Execution_Costs.md). Using that
adjusted price P and its original scale, select the largest whole quantity
q within the ledger portable bound for which `minor_value(q, P, scale, exponent)
+ F <= B`. Reuse the existing ledger function, including its half-even rounding.
If a=0, P=0, no quantity is affordable, or its gross rounds to zero, submit no order.
No fractional units, leverage, shorting, pyramiding or rebalancing. BUY while
holding produces no additional order; SELL while flat produces no order.

An adjusted close beyond the portable price bound submits no entry. Reference
examples below use zero slippage unless stated otherwise.

The quantity is fixed at decision time. The existing ledger settles at the next
eligible open and can reject it for insufficient cash after a price gap. It
does not resize or partially fill the order. Allocation is a close-time target,
not a guarantee about exposure at the future execution price. Rejected entries
do not trigger automatic retries. Final pending orders expire under SIM-001;
neither strategy forces end-of-data liquidation. Existing settlement fees,
range errors and eligibility rules apply unchanged. No new monetary arithmetic
or fill model is introduced.

## Buy-and-hold

Warm-up is one closed bar. At the first observation, emit BUY if flat and a>0;
otherwise HOLD. Thereafter always HOLD, including after a rejected or skipped
entry. Its exit rule is to retain holdings through the final close, with equity
marked by the ledger. Flat prices and equal prices do not alter this rule.

"First eligible open" means the open following the first supplied close. Buying
at the first supplied open would require a pre-replay decision that SIM-001 does
not provide. A one-bar dataset produces a BUY decision whose order expires if
sizeable. Empty/unusable data produces no observations or decisions.

## SMA crossover

For candle i, normalize close exactly as p_i = close_i / 10^price_scale_i.
For n closed bars and period k, SMA_k(n) = (sum p_i for i=n-k+1..n) / k.
Use exact rational arithmetic, including comparisons; no floating tolerances.

No signal until both current and previous slow averages exist: first possible
cross at n=slow+1 (31 for defaults). At n=slow display averages but HOLD.
For n>slow:

- Upward cross: fast(n-1) <= slow(n-1) AND fast(n) > slow(n).
  BUY only if flat and a>0.
- Downward cross: fast(n-1) >= slow(n-1) AND fast(n) < slow(n).
  SELL the entire holding only if long.
- Otherwise HOLD. Current equality never signals; departure from previous
  equality can signal. Constant prices always HOLD. Being already above on the
  first computable average is not a cross. Missing sessions do not add samples;
  unusable coverage is rejected by replay. A rejected buy waits for a new cross.

## Hand-calculated reference examples

The following values are manually calculated, not generated by either strategy.
Use fast=2, slow=3 to fit a ten-bar fixture. Prices below are exact major units;
the test fixture uses exponent/price scale zero, cash 100, fee zero, 100% entry
and explicit cash_buffer_percent=0 to preserve these original hand values.
Opening price equals close in each row. Observations show post-open holdings.

| Bar | Close | Fast SMA (2) | Slow SMA (3) | SMA decision | SMA holdings at close | Buy-and-hold decision |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 3 | — | — | HOLD | 0 | BUY |
| 2 | 2 | 5/2 | — | HOLD | 0 | HOLD |
| 3 | 1 | 3/2 | 2 | HOLD | 0 | HOLD |
| 4 | 2 | 3/2 | 5/3 | HOLD | 0 | HOLD |
| 5 | 3 | 5/2 | 2 | BUY | 0 | HOLD |
| 6 | 4 | 7/2 | 3 | HOLD | 0 | HOLD |
| 7 | 3 | 7/2 | 10/3 | HOLD | 0 | HOLD |
| 8 | 2 | 5/2 | 3 | HOLD | 0 | HOLD |
| 9 | 1 | 3/2 | 2 | HOLD | 0 | HOLD |
| 10 | 2 | 3/2 | 5/3 | HOLD | 0 | HOLD |

At bar 5 the entry quantity is floor(100/3)=33. At bar 6 the opening cost
would be 33×4=132, so the ledger rejects it: cash remains 100, holdings 0.
The downward cross at bar 8 therefore cannot sell. This also checks the rejection
policy independently of indicator math. Buy-and-hold sizes 33 at bar 1 and fills
at bar 2 for 66, leaving cash 34 and holdings 33 through bar 10.

A second execution fixture uses the same closes and bar 6 open=3 (high remains 4).
The SMA buy fills 33 for 99, leaving cash 1. At bar 8 emit SELL; bar 9 open=1
settles 33, leaving cash/equity 34 and holdings zero. All other decisions HOLD.
For direct indicator reference checks, a funded entry at bar 6 gives the same
BUY at bar 5 and SELL at bar 8.

Equality example: closes [2,2,2,3,2,1] give (fast,slow) at bars 3–6 of
(2,2), (5/2,7/3), (5/2,7/3), (3/2,2). Thus HOLD, BUY, HOLD, SELL when funded.
Ten closes of 2 give equal averages throughout and ten HOLD decisions.

### Cash-buffer reference (PR-002b)

With cash/equity 1,000,000 minor units, allocation 100%, fee zero, close 10,100
minor units and the default buffer 2%, B=980,000 and q=97 whole units.
A 1% next-open gap gives price 10,201 and gross 97×10,201=989,497: the order
fills, leaving cash 10,503. A 5% gap gives price 10,605 and gross 1,028,685:
the ledger records `insufficient_cash`, with cash 1,000,000 and holdings zero.
With buffer 0, q=99 and the 1% gap costs 1,009,899, so it is rejected.
With buffer 20, q=79 and the 5% gap costs 837,795, so it fills.
`test_cash_buffer_gap_fill_and_recorded_rejection` checks these hand values
through both registered strategies and the unchanged ledger.

## Open questions

- TODO SIM-002: review and approve the draft entry budget, integer-percent
  configuration, no-retry policy and equality-cross conventions before freezing.
- TODO SIM-004: validate rule and RL implementations against this interface when
  those workstreams begin; they are outside PR-002.
- TODO SIM-002: confirm whether a future benchmark needs a pre-replay allocation
  mode for first-supplied-open buy-and-hold. This draft follows SIM-001 unchanged.
