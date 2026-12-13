"""Built-in strategies. Import at the composition root to register names."""

from fractions import Fraction

from packages.strategy_interface import Decision, Observation, StrategyConfig, register_strategy


class BuyAndHold:
    def __init__(self):
        self.config = None
        self.reset()

    def initialize(self, config: StrategyConfig) -> None:
        if not isinstance(config, StrategyConfig):
            raise ValueError("Expected a validated StrategyConfig")
        self.config = config
        self.reset()

    def reset(self) -> None:
        self.observation = None
        self.attempted = False

    def dispose(self) -> None:
        self.reset()
        self.config = None

    def observe(self, state: Observation) -> None:
        if self.config is None:
            raise ValueError("Strategy is not initialized")
        if not state.history or any(c.instrument_id != self.config.instrument_id for c in state.history):
            raise ValueError("Expected nonempty closed history for the configured instrument")
        self.observation = state

    def _decision(self, action, reason):
        if self.observation is None:
            raise ValueError("observe must precede decide")
        return Decision(action, self.config.instrument_id, self.config.allocation_percent,
                        reason, self.observation.decision_timestamp)

    def decide(self) -> Decision:
        if self.observation is None:
            raise ValueError("observe must precede decide")
        if not self.attempted:
            self.attempted = True
            if not self.observation.account.balances.holdings and self.config.allocation_percent:
                return self._decision("BUY", "first_closed_bar")
        return self._decision("HOLD", "hold_to_end")


class SMACrossover(BuyAndHold):
    def reset(self) -> None:
        super().reset()
        self.previous = None
        self.fast_value = self.slow_value = None

    def observe(self, state: Observation) -> None:
        super().observe(state)
        closes = [Fraction(c.close, 10**c.price_scale) for c in state.history]
        self.previous = None
        self.fast_value = self.slow_value = None
        if len(closes) >= self.config.fast:
            self.fast_value = sum(closes[-self.config.fast:]) / self.config.fast
        if len(closes) >= self.config.slow:
            self.slow_value = sum(closes[-self.config.slow:]) / self.config.slow
        if len(closes) > self.config.slow:
            self.previous = (
                sum(closes[-self.config.fast-1:-1]) / self.config.fast,
                sum(closes[-self.config.slow-1:-1]) / self.config.slow,
            )

    def decide(self) -> Decision:
        if self.observation is None:
            raise ValueError("observe must precede decide")
        if self.previous is None:
            return self._decision("HOLD", "warm_up")
        old_fast, old_slow = self.previous
        holdings = self.observation.account.balances.holdings
        if old_fast <= old_slow and self.fast_value > self.slow_value:
            if not holdings and self.config.allocation_percent:
                return self._decision("BUY", "cross_above")
        if old_fast >= old_slow and self.fast_value < self.slow_value and holdings:
            return self._decision("SELL", "cross_below")
        return self._decision("HOLD", "no_actionable_cross")


register_strategy("buy_and_hold", BuyAndHold)
register_strategy("sma_crossover", SMACrossover)
