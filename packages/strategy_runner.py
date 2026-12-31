"""Adapt registered decisions to existing replay orders and ledger valuation."""

from dataclasses import dataclass

from packages.accounting import MAX_AMOUNT, AccountConfig, Order, minor_value
from packages.simulation import ReplayResult, replay
from packages.strategy_interface import Decision, Observation, StrategyConfig, create_strategy


@dataclass(frozen=True)
class StrategyRun:
    replay: ReplayResult
    decisions: tuple[Decision, ...]


def run_strategy(snapshot, name: str, config: StrategyConfig, *, account: AccountConfig) -> StrategyRun:
    if config.instrument_id != account.instrument_id or config.instrument_id != snapshot.request.instrument_id:
        raise ValueError("Strategy, snapshot and account instruments must match")
    strategy = create_strategy(name)
    decisions = []
    try:
        strategy.initialize(config)
        def decide(now, history, state):
            strategy.observe(Observation(now, history, state))
            decision = strategy.decide()
            if (not isinstance(decision, Decision) or decision.action not in ("BUY", "SELL", "HOLD")
                    or decision.instrument_id != config.instrument_id
                    or decision.decision_timestamp != now
                    or type(decision.allocation_percent) is not int
                    or not 0 <= decision.allocation_percent <= 100
                    or not isinstance(decision.reason, str) or not decision.reason.strip()):
                raise ValueError("Invalid strategy decision")
            decisions.append(decision)
            if decision.action == "HOLD":
                return None
            quantity = state.balances.holdings if decision.action == "SELL" else 0
            if decision.action == "BUY" and not state.balances.holdings:
                candle = history[-1]
                budget = min(state.balances.cash, state.equity * decision.allocation_percent // 100)
                budget = budget * (100 - config.cash_buffer_percent) // 100
                # Reuse ledger rounding; binary search the whole-unit affordable quantity.
                if candle.close > 0 and budget >= account.fee:
                    low, high = 0, MAX_AMOUNT
                    while low < high:
                        mid = (low + high + 1) // 2
                        if minor_value(mid, candle.close, candle.price_scale, account.currency_exponent) + account.fee <= budget:
                            low = mid
                        else:
                            high = mid - 1
                    quantity = low
                    if minor_value(quantity, candle.close, candle.price_scale, account.currency_exponent) == 0:
                        quantity = 0
            if not quantity:
                return None
            return Order(f"strategy-{len(decisions)}", decision.action.lower(), quantity)

        result = replay(snapshot, decide, account=account)
        return StrategyRun(result, tuple(decisions))
    finally:
        strategy.dispose()
