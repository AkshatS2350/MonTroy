# SIM-009 — Replay risk controls

Account configuration supports three optional, inclusive limits. Each accepts a
nonnegative portable integer or `None`. Leaving a limit unset preserves existing
sizing behavior. Zero blocks submissions or new positions as applicable.

| Configuration | Check | Recorded rejection |
| --- | --- | --- |
| `max_order_quantity` | Whole units in a single buy or sell at submission | `order_quantity_limit` |
| `max_pending_orders` | Open orders after processing that candle's fills and before accepting another submission | `pending_order_limit` |
| `max_position_units` | Resulting whole-unit long position at buy settlement | `position_limit` |

At submission, duplicate IDs reject first, then invalid quantities, then the
order quantity and pending limits. Every first submission consumes its ID.
A duplicate produces `duplicate_order_id` without replacing the original order.
Malformed callback return types still raise `ValueError`.

Both market and stop orders use the same limits. At settlement, oversell protection
and the configured buy position cap precede gross and fee calculations. Checks
use the holdings that exist when each order executes. Rejections leave balances,
holdings and fees intact. Orders retain their original quantities. Pending orders
do not reserve cash or holdings.

Recordings pin the configured limits in schema `1.3` and engine `replay-1.3`.
Versions `1.0` through `1.2` remain readable with their original semantics.
Older recordings cannot contain risk limits or repeated order IDs.

Tests cover submission precedence, pending slot reuse, duplicate IDs with a
live stop, settlement-time position limits and recording compatibility.
