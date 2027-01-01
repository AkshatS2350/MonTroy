# SIM-001 · Historical candle replay

## Trusted input boundary

Replay consumes a verified schema 1.1 gateway `Snapshot` for one instrument, exchange and interval. The caller supplies a snapshot from the trusted gateway after schema and checksum verification. The checksum detects changes to the payload. The gateway is responsible for deciding which opens its pinned calendar revision schedules and whether the returned bars cover them. Replay trusts the snapshot's completeness and calendar revision. It does not load a calendar or independently detect omitted sessions. For example, if a producer incorrectly labels a missing session as complete, replay can cross that gap. Replay still checks the supplied rows as described below. Event times use UTC instants. Snapshot retrieval time describes provenance.

## Candle visibility and execution

A candle with `market_timestamp = s` covers the half-open interval from `s` through, but excluding, `s + interval`. At its open, execution can use its opening price for an already queued market order. At its interval end, the strategy receives the final open, high, low, close and volume together. Call the strategy once per completed candle with the close instant and an immutable tuple containing exactly the chronological prefix through that candle. Retained tuples keep their original contents. The strategy receives no snapshot handle, future rows or full-dataset aggregates.

A market order submitted by that callback becomes eligible at the opening event of the first subsequent scheduled candle in the snapshot for the same instrument. Use that candle's open as the execution reference price. For adjacent candles the close and next open have the same timestamp. Process the closing candle, collect its decision, then process the next candle's opening event. For example, a decision on the 09:30–09:35 candle can fill at the 09:35 open. The strategy first sees the 09:35 candle's OHLC at 09:40. An order submitted at Friday's final close waits for the next session's open if that session is present.

## Coverage and termination

The [SIM-006 stop-market extension](SIM-006_Stop_Orders.md) adds persistent stop
orders, eligible from the next candle. Opening gaps use the opening reference;
intrabar touches use the stop reference and are represented at the close before
the callback. Opening events precede touch events; ties use submission order.
Market-order timing and closed-prefix visibility remain as specified above.

| Snapshot condition | Replay outcome |
| --- | --- |
| Available, complete, with candles | Process all completed candles, including the final close decision. At end of input, expire every pending order unfilled. Return `completed`. |
| Complete, empty | Return `no_market_data` with zero callbacks, orders and fills. The gateway reports availability as `unavailable` for an empty snapshot. |
| Partial or unknown coverage | Return `insufficient_data` before inspecting rows, regardless of availability or row count. Produce zero callbacks, orders and fills. |
| Complete, nonempty, unavailable | Return `insufficient_data` with zero callbacks, orders and fills. |

Before any opening event or strategy callback on a complete, available snapshot, replay validates every candle in supplied order. Instrument ID, exchange and interval must match the request. Each opening date in the candle's exchange timezone must fall within the inclusive request dates. Opening instants must strictly increase and intervals must not overlap. A violation anywhere raises `ValueError` before any execution or callback. Replay preserves the supplied order and never repairs malformed history by sorting or deduplicating it. Candle fields and the tuple containing them are read-only through the strategy interface, including after a callback returns.

The gateway marks missing scheduled bars as partial. Scheduled closures are legitimate gaps. An unfinished candle cannot count toward complete coverage. The producer excludes candles retrieved before their interval ends and marks the snapshot partial and uncacheable. The interval end is calculated as a UTC instant. Replay never interpolates a missing open, extends the calendar beyond the snapshot, or invents a liquidation at the final close.

## Acceptance interface

The timing tests exercise `replay(snapshot, decide, account=config)`. The close callback receives time, closed history and a frozen account view. It returns a typed order with identity, side and quantity, or `None` to hold. The opening price establishes the execution reference. Only a successful accounting posting produces a booked fill. See the [portfolio accounting contract](SIM-005_Portfolio_Accounting.md) for eligibility, balances, outcome visibility and failure semantics.
