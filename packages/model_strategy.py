"""Fail-closed model output boundary using the existing strategy protocol."""

from collections.abc import Callable
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StrictInt, StrictStr, field_validator

from packages.market_data import Contract
from packages.strategies import BuyAndHold
from packages.strategy_interface import Decision, Observation


MAX_OUTPUT_BYTES = 65_536


class ModelDecision(Contract):
    action: Literal["BUY", "SELL", "HOLD"]
    instrument_id: Annotated[StrictStr, Field(min_length=1, max_length=64)]
    allocation_percent: Annotated[StrictInt, Field(ge=0, le=100)]
    reason: Annotated[StrictStr, Field(min_length=1, max_length=256)]
    decision_timestamp: AwareDatetime

    @field_validator("reason", "instrument_id")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Expected nonblank text")
        return value


def parse_model_decision(value) -> ModelDecision:
    if isinstance(value, ModelDecision):
        value = value.model_dump(mode="python")
    if isinstance(value, (str, bytes)):
        if len(value.encode("utf-8") if isinstance(value, str) else value) > MAX_OUTPUT_BYTES:
            raise ValueError("Model output exceeds 65536 bytes")
        return ModelDecision.model_validate_json(value)
    if isinstance(value, dict):
        return ModelDecision.model_validate(value)
    raise ValueError("Expected a model decision object or JSON")


class ModelStrategy(BuyAndHold):
    """Caller-owned synchronous inference; invalid output never submits an order.

    Inference receives only the immutable closed observation. Runtime isolation
    and hard deadlines are the caller's responsibility, not this adapter's.
    """

    def __init__(self, infer: Callable[[Observation], object]):
        if not callable(infer):
            raise ValueError("Expected a callable inference provider")
        self.infer = infer
        super().__init__()

    def decide(self) -> Decision:
        if self.observation is None:
            raise ValueError("observe must precede decide")
        try:
            output = parse_model_decision(self.infer(self.observation))
            if (output.instrument_id != self.config.instrument_id
                    or output.decision_timestamp != self.observation.decision_timestamp
                    or output.allocation_percent > self.config.allocation_percent):
                raise ValueError("Model output violates run configuration")
        except Exception:
            # Do not expose provider errors or untrusted output in exported reasons.
            return self._decision("HOLD", "invalid_model_output")
        return Decision(output.action, output.instrument_id, output.allocation_percent,
                        output.reason, self.observation.decision_timestamp)
