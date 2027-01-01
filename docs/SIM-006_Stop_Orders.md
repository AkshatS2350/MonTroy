# SIM-006 — Gap-aware stop-market orders

Status: execution backend implemented; local verification recorded in the issue
register. RL integration and higher-level strategy controls remain separate work.

## Order contract

`Order(order_id, side, quantity, stop_price=None, stop_price_scale=0)` preserves
the existing market-order behavior when `stop_price` is absent. A stop price is
a strict nonnegative integer within the portable bound, expressed in major units
as `stop_price / 10**stop_price_scale`; scale is a strict integer from 0 to 9.
Nonzero scale without a stop price is rejected. The [risk controls](SIM-009_Risk_Controls.md)
apply at submission and settlement. Invalid quantities reject immediately, even
if the trigger is distant.

A valid stop activates on the next supplied candle, never on the candle whose
closing callback submits it. It remains pending until the first trigger or end
of input. `None` from a later callback leaves it active. Triggered rejections are
terminal: the engine does not retry them. At normal termination all remaining
orders expire in submission order at the final close.

## Trigger and fill convention

All comparisons use exact cross-multiplied integer prices across scales.

| Side | Gap/open trigger | Otherwise, intrabar trigger | Execution reference |
| --- | --- | --- | --- |
| Buy | Open >= stop | High >= stop | Opening quote for a gap; stop quote for a touch |
| Sell | Open <= stop | Low <= stop | Opening quote for a gap; stop quote for a touch |

Equality triggers. Gap fills use the actual opening reference, even when that
price is worse than the stop. The existing adverse slippage and fixed fee apply
once. For gap fills the quote scale is the candle scale; for touches it is the
stop scale. Gross settlement retains aggregate half-even rounding. The normal
cash, holdings, portable-range and sub-minor rejection checks remain in force.

OHLC does not identify the instant of an intrabar touch. This model timestamps
such fills at the candle close, before the close callback, without claiming
tick-level timing. All opening events execute first, then intrabar-touch events.
Within each phase, submission order breaks ties. Multiple touches are not ordered
by a guessed high/low path. Positions and cash are checked at actual processing
time, so an opening fill can fund a later touch in the same candle.

Callbacks continue to receive only the closed prefix. They see all successful
postings and terminal outcomes processed before that close. Previously retained
account views remain immutable. A settlement range error aborts at its event
time and preserves earlier successful fills; the close callback is skipped.

## Example

```python
from packages.accounting import Order
from packages.simulation import replay

def decide(now, history, state):
    if len(history) == 1:
        return Order("entry", "buy", 1)
    if len(history) == 2 and state.balances.holdings:
        return Order("protect", "sell", 1, stop_price=900, stop_price_scale=2)
    return None

result = replay(snapshot, decide, account=account)
```

If the sell stop is 9.00 and the next open gaps to 8.00, the reference fill is
8.00. If the candle instead opens at 10.00 and its low reaches 8.50, the reference
fill is 9.00, represented at the close. Slippage/fees then apply to those references.

## Recordings and scope

Recordings from schema `1.2` / engine `replay-1.2` onward include stop fields.
Schema `1.0` and `1.1` market recordings remain readable; stop orders cannot be
labeled as either older version. Market orders omit unused stop fields from
canonical financial results, preserving legacy result bytes. Stop results include
their actual trigger configuration so changed triggers fail result verification
when they change the result.

This is a stop-market backend via the replay `Order` API. It does not add trailing
stops, stop limits, cancellation/replacement, OCO groups, reserved cash/holdings,
or automatic protective stops to named/JSON strategies. Each callback can submit
one order; several untriggered stops may coexist. Strategies must track their
own pending submissions and avoid accumulating unwanted orders. Conflicting
orders remain independent and can receive cash/holdings rejections. Pending-order
limits and reservation policies belong to SIM-009.

## Verification

`tests/test_stop_orders.py` covers both sides at open gaps and exact/intrabar
touches, next-candle eligibility, weekend persistence, expiry ordering, mixed
scales, multiple simultaneous orders, slippage/fees, zero prices, invalid inputs,
terminal rejection, atomic overflow and JSON replay. Legacy financial-byte tests
use independently specified market-order results for versions 1.0 and 1.1.

The full SIM-006 acceptance criterion still needs evidence that RL training uses
the same execution model. This backend alone does not establish training parity.
