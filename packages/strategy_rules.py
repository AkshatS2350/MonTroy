"""Bounded, versioned JSON rules evaluated against the closed observation only."""

from fractions import Fraction
from typing import Annotated, Literal

from pydantic import Field, StrictInt, StrictStr, model_validator

from packages.accounting import MAX_AMOUNT, AccountConfig
from packages.market_data import Contract
from packages.strategies import BuyAndHold
from packages.strategy_interface import Decision, StrategyConfig
from packages.strategy_runner import StrategyRun, run_strategy_instance


MAX_SPEC_BYTES = 65_536
Period = Annotated[StrictInt, Field(ge=1, le=10_000)]
Percent = Annotated[StrictInt, Field(ge=0, le=100)]


class CloseOperand(Contract):
    kind: Literal["close"]


class SMAOperand(Contract):
    kind: Literal["sma"]
    period: Period


class ConstantOperand(Contract):
    kind: Literal["constant"]
    value: Annotated[StrictInt, Field(ge=0, le=MAX_AMOUNT)]
    scale: Annotated[StrictInt, Field(ge=0, le=9)] = 0


Operand = Annotated[CloseOperand | SMAOperand | ConstantOperand, Field(discriminator="kind")]


class Condition(Contract):
    left: Operand
    operator: Literal["gt", "gte", "lt", "lte", "eq", "crosses_above", "crosses_below"]
    right: Operand


class StrategySpec(Contract):
    schema_version: Literal["1.0"] = "1.0"
    kind: Literal["buy_and_hold", "rules"]
    instrument_id: Annotated[StrictStr, Field(min_length=1, max_length=64)]
    allocation_percent: Percent = 100
    cash_buffer_percent: Annotated[StrictInt, Field(ge=0, le=20)] = 2
    entry: Annotated[tuple[Condition, ...], Field(max_length=16)] = ()
    exit: Annotated[tuple[Condition, ...], Field(max_length=16)] = ()

    @model_validator(mode="after")
    def validate_spec(self):
        self.strategy_config()
        if self.kind == "rules" and not self.entry:
            raise ValueError("rules require at least one entry condition")
        if self.kind == "buy_and_hold" and (self.entry or self.exit):
            raise ValueError("buy_and_hold cannot contain entry or exit conditions")
        return self

    def strategy_config(self) -> StrategyConfig:
        return StrategyConfig(self.instrument_id, self.allocation_percent,
                              cash_buffer_percent=self.cash_buffer_percent)


def parse_strategy_spec(value: str | bytes | dict | StrategySpec) -> StrategySpec:
    if isinstance(value, StrategySpec):
        # Python mode retains invalid bool/int distinctions in model_copy inputs.
        value = value.model_dump(mode="python")
    if isinstance(value, (str, bytes)):
        if len(value.encode("utf-8") if isinstance(value, str) else value) > MAX_SPEC_BYTES:
            raise ValueError("strategy spec exceeds 65536 bytes")
        return StrategySpec.model_validate_json(value)
    if isinstance(value, dict):
        return StrategySpec.model_validate(value)
    raise ValueError("Expected a JSON strategy specification")


def predefined_spec(name: str, instrument_id: str, *, fast: int = 10, slow: int = 30,
                    allocation_percent: int = 100, cash_buffer_percent: int = 2) -> StrategySpec:
    # Keep built-in parameter validation, including fast < slow, identical.
    StrategyConfig(instrument_id, allocation_percent, fast, slow, cash_buffer_percent)
    common = dict(instrument_id=instrument_id, allocation_percent=allocation_percent,
                  cash_buffer_percent=cash_buffer_percent)
    if name == "buy_and_hold":
        return StrategySpec(kind="buy_and_hold", **common)
    if name != "sma_crossover":
        raise ValueError(f"Unknown predefined strategy: {name}")
    left, right = SMAOperand(kind="sma", period=fast), SMAOperand(kind="sma", period=slow)
    return StrategySpec(kind="rules", **common,
                        entry=(Condition(left=left, operator="crosses_above", right=right),),
                        exit=(Condition(left=left, operator="crosses_below", right=right),))


class RuleStrategy(BuyAndHold):
    """The same lifecycle/decision protocol as named strategies; no eval or code."""

    def __init__(self, spec: StrategySpec):
        self.spec = parse_strategy_spec(spec)
        super().__init__()

    def initialize(self, config: StrategyConfig) -> None:
        if config != self.spec.strategy_config():
            raise ValueError("Rule strategy configuration differs from its specification")
        super().initialize(config)

    def _value(self, operand, offset=0):
        history = self.observation.history
        end = len(history) - offset
        if end < 1:
            return None
        if isinstance(operand, ConstantOperand):
            return Fraction(operand.value, 10**operand.scale)
        if isinstance(operand, CloseOperand):
            candle = history[end-1]
            return Fraction(candle.close, 10**candle.price_scale)
        if end < operand.period:
            return None
        return sum(Fraction(c.close, 10**c.price_scale)
                   for c in history[end-operand.period:end]) / operand.period

    def _condition(self, condition):
        left, right = self._value(condition.left), self._value(condition.right)
        if left is None or right is None:
            return None
        operator = condition.operator
        if operator in ("crosses_above", "crosses_below"):
            old_left, old_right = self._value(condition.left, 1), self._value(condition.right, 1)
            if old_left is None or old_right is None:
                return None
            return (old_left <= old_right and left > right) if operator == "crosses_above" else (
                old_left >= old_right and left < right
            )
        return {"gt": left > right, "gte": left >= right, "lt": left < right,
                "lte": left <= right, "eq": left == right}[operator]

    def decide(self) -> Decision:
        if self.spec.kind == "buy_and_hold":
            return super().decide()
        if self.observation is None:
            raise ValueError("observe must precede decide")
        holding = bool(self.observation.account.balances.holdings)
        conditions = self.spec.exit if holding else self.spec.entry
        if not conditions:
            return self._decision("HOLD", "no_exit_rule")
        matches = [self._condition(condition) for condition in conditions]
        if any(match is None for match in matches):
            return self._decision("HOLD", "warm_up")
        if all(matches) and (holding or self.config.allocation_percent):
            return self._decision("SELL" if holding else "BUY", "exit_rule" if holding else "entry_rule")
        return self._decision("HOLD", "no_actionable_rule")


def run_rule_strategy(snapshot, spec: str | bytes | dict | StrategySpec, *, account: AccountConfig) -> StrategyRun:
    validated = parse_strategy_spec(spec)
    return run_strategy_instance(snapshot, RuleStrategy(validated),
                                 validated.strategy_config(), account=account)
