"""Fail-closed model output boundary using the existing strategy protocol."""

from collections.abc import Callable
import math
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StrictInt, StrictStr, field_validator

from packages.market_data import Contract
from packages.strategies import BuyAndHold
from packages.strategy_interface import Decision, Observation


MAX_OUTPUT_BYTES = 65_536
_WORKER_CLEANUP_SECONDS = 1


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


class _InferenceTimeout(Exception):
    pass


class _WorkerCleanupError(RuntimeError):
    pass


def _write_worker_decision(infer: Callable[[Observation], object], observation: Observation,
                           result_path: Path) -> None:
    try:
        decision = parse_model_decision(infer(observation))
        result_path.write_bytes(decision.model_dump_json().encode("utf-8"))
    except Exception:
        # A missing result signals failure without transmitting provider diagnostics.
        return


def _infer_with_deadline(infer: Callable[[Observation], object], observation: Observation,
                         timeout_seconds: float) -> ModelDecision:
    with TemporaryDirectory(prefix="montroy-inference-") as directory:
        result_path = Path(directory) / "decision.json"
        worker = get_context("spawn").Process(
            target=_write_worker_decision, args=(infer, observation, result_path), daemon=True,
        )
        deadline = monotonic() + timeout_seconds
        try:
            worker.start()
            worker.join(max(0.0, deadline - monotonic()))
            if worker.is_alive() or monotonic() >= deadline:
                raise _InferenceTimeout
            if worker.exitcode != 0:
                raise ValueError("Model worker failed")
            # Read only after worker exit. A partial response cannot block the wait.
            with result_path.open("rb") as result:
                return parse_model_decision(result.read(MAX_OUTPUT_BYTES + 1))
        finally:
            if worker.pid is not None and worker.is_alive():
                worker.terminate()
                worker.join(_WORKER_CLEANUP_SECONDS)
                if worker.is_alive():
                    worker.kill()
                    worker.join(_WORKER_CLEANUP_SECONDS)
                if worker.is_alive():
                    raise _WorkerCleanupError("Could not stop inference worker")
            worker.close()


class ModelStrategy(BuyAndHold):
    """Validated inference with an optional per-decision process deadline.

    Timed providers must be picklable under multiprocessing's spawn method.
    """

    def __init__(self, infer: Callable[[Observation], object], *, timeout_seconds: float | None = None):
        if not callable(infer):
            raise ValueError("Expected a callable inference provider")
        if timeout_seconds is not None and (
            type(timeout_seconds) not in (int, float) or not 0 < timeout_seconds <= 86_400
            or not math.isfinite(timeout_seconds)
        ):
            raise ValueError("timeout_seconds must be a finite number greater than 0 and at most 86400")
        self.infer = infer
        self.timeout_seconds = timeout_seconds
        super().__init__()

    def decide(self) -> Decision:
        if self.observation is None:
            raise ValueError("observe must precede decide")
        try:
            if self.timeout_seconds is None:
                output = parse_model_decision(self.infer(self.observation))
            else:
                output = _infer_with_deadline(self.infer, self.observation, self.timeout_seconds)
            if (output.instrument_id != self.config.instrument_id
                    or output.decision_timestamp != self.observation.decision_timestamp
                    or output.allocation_percent > self.config.allocation_percent):
                raise ValueError("Model output violates run configuration")
        except _InferenceTimeout:
            return self._decision("HOLD", "model_inference_timeout")
        except _WorkerCleanupError:
            raise
        except Exception:
            # Do not expose provider errors or untrusted output in exported reasons.
            return self._decision("HOLD", "invalid_model_output")
        return Decision(output.action, output.instrument_id, output.allocation_percent,
                        output.reason, self.observation.decision_timestamp)
