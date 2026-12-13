# SIM-005 · Portfolio accounting contract

**Draft for review.** This contract proposes a single-instrument, single-currency cash account for historical replay. Start with configured nonnegative cash, zero holdings and zero cumulative fees. The ledger receives the order side and quantity together with the eligible open from the [replay timing contract](SIM-001_Timing_Contract.md). A reference-price event becomes a booked trade only after the account can settle it.

## Units and rounding

| Value | Proposed representation |
| --- | --- |
| Cash, fees, settled trade value and equity | Integer minor units of the configured account currency. Pin its decimal exponent `d` in the run configuration. For a USD fixture, `d = 2` and 1234 means USD 12.34. |
| Price | Preserve the candle's nonnegative integer price `p` and its `price_scale = s`. One unit costs `p / 10^s` major currency units. Require the candle currency to match the account currency before the first decision. |
| Quantity | A positive whole number of instrument units per order. Side is a separate field, `buy` or `sell`. Holdings are a nonnegative whole number. Reject zero, negative, fractional and boolean order quantities as `invalid_quantity`. |
| Fee | Pin a nonnegative fixed integer fee in account minor units per booked trade. Charge it once for the full quantity. A configured fee of zero is valid. |

Calculate gross trade value as `G = round_half_even(q × p × 10^d / 10^s)` using exact integer or decimal arithmetic. Round once on the extended quantity. At an exact half, select the even minor unit. Fixed fees already have settlement precision. For a mark, use the same formula with total holdings and the visible mark price. Use exact intermediate products. Proposed portable bound for each stored nonnegative integer is `2^53 − 1`. An out-of-range input or resulting balance, fee total or equity raises an accounting range error before committing the event.

## Order settlement

Submission at a candle close queues the order. At the next eligible open, use that open as the execution price under the proposed zero-slippage configuration. Evaluate the order against the balances immediately before execution. Let `C` be cash, `H` holdings, `F` the fixed fee and `q` the requested quantity.

| Side | Check at the eligible open | Atomic posting on success |
| --- | --- | --- |
| Buy | Require `C >= G + F`. Otherwise reject with `insufficient_cash`. | Cash becomes `C − G − F`; holdings become `H + q`. |
| Sell | First require `H >= q`, else reject with `insufficient_holdings`. Then require `C + G >= F`, else reject with `insufficient_cash`. | Cash becomes `C + G − F`; holdings become `H − q`. |

Book the full quantity, increment cumulative fees by `F`, and append one trade recording the order identity, execution instant, side, quantity, price and scale, gross value and fee in the same posting. Each order has one terminal outcome. Record a rejection reason and consume the order on failure. A rejected or expired order contributes zero cash movement, position movement and fees. A final pending order expires at dataset end. Existing positions carry through the final close.

## Balance invariants

For every committed prefix of the trade log, including the empty prefix, independently recompute:

- Cash equals starting cash plus gross sales minus gross purchases minus all booked fees.
- Holdings equal purchased units minus sold units. Cash and holdings stay nonnegative after every posting.
- Cumulative fees equal the sum of booked trade fees. Each booked order contributes exactly one trade.
- At a completed candle close, equity equals cash plus the rounded market value of total holdings at that close. Marking changes valuation only. At dataset end use the last visible close. An empty run starting flat has equity equal to starting cash.

## Decisions requiring review

| Decision | Proposed choice and consequence |
| --- | --- |
| Instrument scope | Support whole units, matching currency and unadjusted prices first. Fractional lots, FX and corporate-action postings need explicit unit and settlement rules before those datasets are eligible. |
| Precision and portability | Approve the pinned currency exponent, half-even aggregate rounding and portable integer limit. The limit permits lossless JSON numbers in browser consumers and caps portfolio size. |
| Execution costs | Approve the fixed per-trade fee and zero slippage for the first accounting fixtures. SIM-006 owns the later slippage model and its price rounding. Choose production fee amounts separately. |
| Buying power and settlement | Approve full fills, immediate cash settlement and checks at execution. A gap can make an order unaffordable. A sale whose fee exceeds proceeds can use existing cash for the difference. |
| Performance reporting | The draft defines close-marked equity. Realized P&L needs a cost-basis and fee-allocation decision before reporting it. |

## Proposed acceptance tests

Use a two-decimal account and integer minor-unit balances unless specified. Assert balances, fees and terminal order outcomes after each step.

| Case | Fixture and expected result |
| --- | --- |
| Round trip and close mark | Start with 1000. Buy 3 at 125 (scale 2), fee 2. Cash is 623, holdings 3, fees 2. Mark at 140 for equity 1043. Sell all 3 at 140 with fee 2. End with cash and equity 1041, holdings 0 and fees 4. |
| Exact buying power and a gap | Start with 100 and fee 1. Buying 1 at 99 spends exactly 100. In a fresh run, submit at a close of 99 and open at 100. Reject for insufficient cash with cash 100, zero holdings and zero fees. |
| Sell limits | From holdings 2, request a sale of 3 and expect `insufficient_holdings`. From cash 0 and holdings 1, sell 1 for gross 1 with fee 2 and expect `insufficient_cash`. Repeat with cash 1 and expect cash 0 and holdings 0 after settlement. |
| Scale and midpoint ties | With price scale 3, buying 3 at 1005 gives gross 302 (301.5 rounds up). Buying 1 at 1005 gives gross 100 (100.5 rounds down). Price 12 at scale 0 gives gross 1200 for one unit. Verify that the trade retains each original integer price and scale. |
| Input limits | Try quantities 0, −1, 0.5 and true. Each yields `invalid_quantity` and zero postings. Reject a currency mismatch before callbacks. Exercise the maximum stored integer, a large exact intermediate with an in-range result, and a sale causing cash overflow. Overflow must leave the posting uncommitted. |
| Terminal events | A final-close buy expires with zero fees. A position opened earlier retains its units and is valued at the final close. A complete empty snapshot leaves starting cash and equity intact. |
| Reconciliation | Replay a mixed sequence of buys, sells, holds, rejections and expiry. Independently sum the trade log after each event and check all four invariants. Replaying the same snapshot, decisions and fee configuration yields identical postings and balances. |
