"""Strategy contract and name registry; independent of concrete strategies."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from packages.accounting import AccountView
from packages.market_data import Candle


@dataclass(frozen=True)
class StrategyConfig:
    instrument_id: str
    allocation_percent: int = 100
    fast: int = 10
    slow: int = 30
    cash_buffer_percent: int = 2

    def __post_init__(self):
        if not isinstance(self.instrument_id, str) or not self.instrument_id.strip():
            raise ValueError("instrument_id must be a nonblank string")
        if type(self.allocation_percent) is not int or not 0 <= self.allocation_percent <= 100:
            raise ValueError("allocation_percent must be an integer from 0 to 100")
        if type(self.cash_buffer_percent) is not int or not 0 <= self.cash_buffer_percent <= 20:
            raise ValueError("cash_buffer_percent must be an integer from 0 to 20")
        if any(type(p) is not int or p <= 0 for p in (self.fast, self.slow)):
            raise ValueError("fast and slow must be positive integer periods")
        if self.fast >= self.slow:
            raise ValueError("fast must be less than slow")


@dataclass(frozen=True)
class Observation:
    decision_timestamp: datetime
    history: tuple[Candle, ...]
    account: AccountView


@dataclass(frozen=True)
class Decision:
    action: Literal["BUY", "SELL", "HOLD"]
    instrument_id: str
    allocation_percent: int
    reason: str
    decision_timestamp: datetime


class Strategy(Protocol):
    def initialize(self, config: StrategyConfig) -> None: ...
    def observe(self, state: Observation) -> None: ...
    def decide(self) -> Decision: ...
    def reset(self) -> None: ...
    def dispose(self) -> None: ...


_registry: dict[str, type[Strategy]] = {}


def register_strategy(name: str, factory: type[Strategy]) -> None:
    if not name or name in _registry:
        raise ValueError(f"Strategy name is empty or already registered: {name}")
    _registry[name] = factory


def create_strategy(name: str) -> Strategy:
    if name not in _registry:
        raise ValueError(f"Unknown strategy: {name}")
    return _registry[name]()
