"""Versioned order recordings with canonical financial-result verification."""

from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StrictBool, StrictFloat, StrictInt, StrictStr, model_validator

from packages.accounting import AccountConfig, AccountView, Order
from packages.market_data import Candle, Contract, Snapshot, canonical_json
from packages.simulation import ReplayResult, replay


ENGINE_VERSION = "replay-1.3"


class RecordedAccount(Contract):
    instrument_id: StrictStr
    currency: StrictStr
    currency_exponent: StrictInt
    starting_cash: StrictInt
    fee: StrictInt
    slippage_bps: StrictInt = 0
    max_order_quantity: StrictInt | None = None
    max_pending_orders: StrictInt | None = None
    max_position_units: StrictInt | None = None

    @model_validator(mode="after")
    def validate_account(self):
        AccountConfig(**self.model_dump())
        return self


class RecordedOrder(Contract):
    order_id: StrictStr
    side: Literal["buy", "sell"]
    quantity: StrictInt | Annotated[StrictFloat, Field(allow_inf_nan=False)] | StrictBool | StrictStr | None
    stop_price: StrictInt | None = None
    stop_price_scale: StrictInt = 0

    @model_validator(mode="after")
    def validate_order(self):
        Order(**self.model_dump())
        return self


class RecordedStep(Contract):
    timestamp: AwareDatetime
    order: RecordedOrder | None


class ReplayRecording(Contract):
    schema_version: Literal["1.0", "1.1", "1.2", "1.3"] = "1.3"
    engine_version: Literal["replay-1.0", "replay-1.1", "replay-1.2", "replay-1.3"] = ENGINE_VERSION
    snapshot_checksum: str = Field(pattern=r"^[a-f0-9]{64}$")
    account: RecordedAccount
    steps: tuple[RecordedStep, ...]
    result_json: StrictStr

    @model_validator(mode="after")
    def validate_version_pair(self):
        if self.engine_version != f"replay-{self.schema_version}":
            raise ValueError("Recording schema and engine versions must match")
        if self.engine_version == "replay-1.0" and self.account.slippage_bps != 0:
            raise ValueError("Legacy replay-1.0 recordings require zero slippage")
        if self.schema_version in ("1.0", "1.1"):
            if any(step.order is not None and step.order.stop_price is not None for step in self.steps):
                raise ValueError("Stop orders require replay-1.2 or later")
        if self.schema_version != "1.3":
            limits = (self.account.max_order_quantity, self.account.max_pending_orders,
                      self.account.max_position_units)
            if any(limit is not None for limit in limits):
                raise ValueError("Risk limits require replay-1.3")
            order_ids = [step.order.order_id for step in self.steps if step.order is not None]
            if len(order_ids) != len(set(order_ids)):
                raise ValueError("Duplicate order outcomes require replay-1.3")
        return self


def canonical_result(result: ReplayResult) -> bytes:
    """Only financial state and replay events; no export or hardware metadata."""
    def normalize(value):
        if isinstance(value, datetime):
            return value.astimezone(UTC).isoformat()
        if isinstance(value, dict):
            if "stop_price" in value and value["stop_price"] is None:
                # Preserve legacy market-order financial bytes exactly.
                value = {key: item for key, item in value.items()
                         if key not in ("stop_price", "stop_price_scale")}
            return {key: normalize(item) for key, item in value.items()}
        if isinstance(value, (tuple, list)):
            return [normalize(item) for item in value]
        return value

    return canonical_json(normalize(asdict(result)))


def _verified_snapshot(snapshot: Snapshot) -> Snapshot:
    # Revalidate even model_copy/model_construct inputs before invoking callbacks.
    return Snapshot.model_validate(snapshot.model_dump(mode="python"))


def record_replay(
    snapshot: Snapshot,
    decide: Callable[[datetime, tuple[Candle, ...], AccountView], Order | None],
    *, account: AccountConfig,
) -> ReplayRecording:
    snapshot = _verified_snapshot(snapshot)
    recorded_account = RecordedAccount(**asdict(account))
    steps = []

    def capture(now, history, state):
        order = decide(now, history, state)
        if order is not None and not isinstance(order, Order):
            raise ValueError("Expected an Order or None")
        steps.append(RecordedStep(timestamp=now, order=(
            RecordedOrder(**asdict(order)) if order is not None else None
        )))
        return order

    result = replay(snapshot, capture, account=account)
    return ReplayRecording(
        snapshot_checksum=snapshot.checksum,
        account=recorded_account,
        steps=tuple(steps), result_json=canonical_result(result).decode("utf-8"),
    )


def replay_recording(snapshot: Snapshot, recording: ReplayRecording) -> ReplayResult:
    """Fail closed on incompatible inputs, missing steps, or changed outcomes."""
    snapshot = _verified_snapshot(snapshot)
    recording = ReplayRecording.model_validate(recording.model_dump(mode="python"))
    if snapshot.checksum != recording.snapshot_checksum:
        raise ValueError("Recording snapshot checksum mismatch")
    account = AccountConfig(**recording.account.model_dump())
    index = 0

    def playback(now, history, state):
        nonlocal index
        if index >= len(recording.steps):
            raise ValueError("Recording is missing a decision step")
        step = recording.steps[index]
        if step.timestamp != now:
            raise ValueError("Recording decision timestamp mismatch")
        index += 1
        return Order(**step.order.model_dump()) if step.order is not None else None

    result = replay(snapshot, playback, account=account)
    if index != len(recording.steps):
        raise ValueError("Recording has unused decision steps")
    if canonical_result(result).decode("utf-8") != recording.result_json:
        raise ValueError("Recording financial result mismatch")
    return result
