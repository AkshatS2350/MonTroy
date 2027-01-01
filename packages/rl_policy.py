"""Shared AI-012 feature encoder and action adapter for training and inference."""

from collections.abc import Callable
from dataclasses import asdict, dataclass
from fractions import Fraction
from functools import partial
import struct

from packages.model_strategy import ModelStrategy
from packages.strategy_interface import Decision, Observation, StrategyConfig


CONTRACT_VERSION = "montroy-rl/1.0"
FEATURE_ORDER = ("close_return", "body_return", "range", "cash_share", "position_share", "is_long")
ACTION_ORDER = ("HOLD", "BUY", "SELL")
_PPM = 1_000_000
_FLOAT32_ROW = struct.Struct("<6f")

ActionMask = tuple[bool, bool, bool]
Policy = Callable[[tuple[float, ...], ActionMask], object]


@dataclass(frozen=True)
class EncodedObservation:
    features_ppm: tuple[int, ...] | None
    mask: ActionMask

    @property
    def ready(self) -> bool:
        return self.features_ppm is not None

    @property
    def features_float32(self) -> tuple[float, ...] | None:
        """One model input row. Python floats contain the exact float32 values."""
        if self.features_ppm is None:
            return None
        return _FLOAT32_ROW.unpack(_FLOAT32_ROW.pack(*(value / _PPM for value in self.features_ppm)))


def _ready(observation: Observation) -> bool:
    equity = observation.account.equity
    if len(observation.history) < 2 or equity is None or equity <= 0:
        return False
    previous, current = observation.history[-2:]
    return previous.close > 0 and current.open > 0 and current.close > 0


def _action_mask(observation: Observation, config: StrategyConfig, ready: bool) -> ActionMask:
    holding = observation.account.balances.holdings > 0
    return (True, ready and not holding and config.allocation_percent > 0, ready and holding)


def _quantize(value: Fraction) -> int:
    return round(max(-1, min(1, value)) * _PPM)


def encode_observation(observation: Observation, config: StrategyConfig) -> EncodedObservation:
    """Encode a valid closed-prefix observation from the common replay runner."""
    ready = _ready(observation)
    mask = _action_mask(observation, config, ready)
    if not ready:
        return EncodedObservation(None, mask)

    previous, current = observation.history[-2:]
    prior_close = Fraction(previous.close, 10**previous.price_scale)
    close = Fraction(current.close, 10**current.price_scale)
    cash = observation.account.balances.cash
    equity = observation.account.equity
    ratios = (
        (close - prior_close) / prior_close,
        Fraction(current.close - current.open, current.open),
        Fraction(current.high - current.low, current.close),
        Fraction(cash, equity),
        Fraction(equity - cash, equity),
        Fraction(int(observation.account.balances.holdings > 0)),
    )
    return EncodedObservation(tuple(map(_quantize, ratios)), mask)


def adapt_action(observation: Observation, config: StrategyConfig, index: object) -> Decision:
    """Map a policy index to the existing standard decision at this close."""
    ready = _ready(observation)
    mask = _action_mask(observation, config, ready)
    if not ready:
        action, reason = "HOLD", "rl_not_ready"
    elif type(index) is not int or not 0 <= index < len(ACTION_ORDER) or not mask[index]:
        action, reason = "HOLD", "invalid_model_output"
    else:
        action, reason = ACTION_ORDER[index], "rl_policy"
    return Decision(action, config.instrument_id, config.allocation_percent, reason,
                    observation.decision_timestamp)


def _infer_decision(policy: Policy, observation: Observation, *, config: StrategyConfig | None = None) -> dict:
    if config is None:
        raise ValueError("RL strategy is not initialized")
    encoded = encode_observation(observation, config)
    features = encoded.features_float32
    index = policy(features, encoded.mask) if features is not None else None
    return asdict(adapt_action(observation, config, index))


class RLStrategy(ModelStrategy):
    """Feed a policy only its model inputs and use the common execution path."""

    def __init__(self, policy: Policy, *, timeout_seconds: float | None = None):
        if not callable(policy):
            raise ValueError("Expected a callable RL policy")
        super().__init__(partial(_infer_decision, policy), timeout_seconds=timeout_seconds)
        self.policy = policy

    def initialize(self, config: StrategyConfig) -> None:
        super().initialize(config)
        self.infer = partial(_infer_decision, self.policy, config=config)

    def decide(self) -> Decision:
        if self.observation is not None and not _ready(self.observation):
            return adapt_action(self.observation, self.config, None)
        return super().decide()

    def dispose(self) -> None:
        super().dispose()
        self.infer = partial(_infer_decision, self.policy)
