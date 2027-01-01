"""Synthetic-only HTTP gateway for PR-001."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from packages.market_data import (
    Candle, CandleRequest, Interval, ProviderCapabilities, ResponseProvenance, ResponseStatus, Snapshot,
    make_snapshot,
)
from services.market_gateway.providers import CandleSchedule, MarketDataProvider, SyntheticProvider


class GatewayResponse(ResponseStatus, ResponseProvenance):
    source: str = "market_gateway"
    market_timestamp: None = None


class HealthResponse(GatewayResponse):
    service: str = "market_gateway"


class CapabilitiesResponse(GatewayResponse):
    provider: ProviderCapabilities


class ErrorResponse(GatewayResponse):
    detail: str


def synthetic_status(*, available: bool = True, complete: bool = False) -> ResponseStatus:
    return ResponseStatus(
        freshness="not_applicable",
        completeness="complete" if complete else "unknown",
        origin="synthetic",
        availability="available" if available else "unavailable",
    )


def _strictly_ordered(timestamps: tuple[datetime, ...]) -> bool:
    return (
        all(isinstance(stamp, datetime) and stamp.utcoffset() is not None for stamp in timestamps)
        and all(left < right for left, right in zip(timestamps, timestamps[1:]))
    )


def _validate_provider_schedule(schedule: CandleSchedule) -> None:
    if (not isinstance(schedule, CandleSchedule)
            or not isinstance(schedule.revision, str) or not schedule.revision.strip()
            or not isinstance(schedule.timestamps, tuple)
            or not _strictly_ordered(schedule.timestamps)):
        raise HTTPException(502, "Provider returned an invalid candle schedule.")


def _validate_provider_candles(
    rows: tuple[Candle, ...], request: CandleRequest, capabilities: ProviderCapabilities,
) -> tuple[Candle, ...]:
    # Revalidate even frozen Pydantic instances: model_copy(update=...) is not validated.
    if not isinstance(rows, tuple) or not all(isinstance(row, Candle) for row in rows):
        raise HTTPException(502, "Provider returned invalid candle records.")
    try:
        candles = tuple(Candle.model_validate(dict(row)) for row in rows)
    except ValidationError as exc:
        raise HTTPException(502, "Provider returned invalid candle records.") from exc
    compatible = next(item for item in capabilities.exchanges
                      if item.exchange == request.exchange and request.interval in item.intervals)
    for candle in candles:
        if ((candle.instrument_id, candle.exchange, candle.interval)
                != (request.instrument_id, request.exchange, request.interval)
                or candle.source != capabilities.source
                or candle.origin != "synthetic"
                or candle.adjustment not in compatible.adjustments
                or candle.currency != candles[0].currency
                or candle.exchange_timezone != candles[0].exchange_timezone):
            raise HTTPException(502, "Provider returned incompatible candle metadata.")
    if not _strictly_ordered(tuple(candle.market_timestamp for candle in candles)):
        raise HTTPException(502, "Provider returned unordered or duplicate candles.")
    return candles


def create_app(provider: MarketDataProvider) -> FastAPI:
    app = FastAPI(
        title="EquiTerm Market Gateway", openapi_url=None, docs_url=None,
        redoc_url=None, redirect_slashes=False,
    )

    def error_response(code: int, detail: str, headers=None) -> JSONResponse:
        payload = ErrorResponse(
            **synthetic_status(available=False).model_dump(),
            retrieved_at=datetime.now(UTC),
            detail=detail,
        )
        return JSONResponse(
            payload.model_dump(mode="json"),
            status_code=code,
            headers={**(headers or {}), "Cache-Control": "no-store"},
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return error_response(exc.status_code, str(exc.detail), exc.headers)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, exc: RequestValidationError) -> JSONResponse:
        detail = "; ".join(
            f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in exc.errors()
        )
        return error_response(422, detail)

    @app.exception_handler(Exception)
    async def internal_error(_request: Request, _exc: Exception) -> JSONResponse:
        return error_response(500, "Internal server error")

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(**synthetic_status().model_dump(), retrieved_at=datetime.now(UTC))

    @app.get("/capabilities", response_model=CapabilitiesResponse)
    def capabilities() -> CapabilitiesResponse:
        return CapabilitiesResponse(
            **synthetic_status(complete=True).model_dump(),
            retrieved_at=datetime.now(UTC),
            provider=provider.capabilities,
        )

    @app.get("/snapshots", response_model=Snapshot)
    def snapshot(
        response: Response,
        instrument_id: Annotated[str, Query(min_length=1, max_length=64)],
        exchange: str,
        interval: Interval,
        start: date,
        end: date,
        seed: Annotated[int, Query(ge=0, le=2**32 - 1)] = 0,
    ) -> Snapshot:
        if not timedelta(0) <= end - start <= timedelta(days=30):
            raise HTTPException(422, "Start and end must span 1 to 31 inclusive calendar days.")
        provider_capabilities = provider.capabilities
        if not any(
            item.exchange == exchange and interval in item.intervals
            for item in provider_capabilities.exchanges
        ):
            raise HTTPException(422, "Unsupported exchange or interval.")
        request = CandleRequest(
            instrument_id=instrument_id, exchange=exchange, interval=interval,
            start=start, end=end, seed=seed,
        )
        schedule = provider.schedule(request)
        _validate_provider_schedule(schedule)
        candles = _validate_provider_candles(provider.candles(request), request, provider_capabilities)
        expected = set(schedule.timestamps)
        received = {candle.market_timestamp for candle in candles}
        if len(received) != len(candles) or not received <= expected:
            raise HTTPException(502, "Provider returned duplicate or unscheduled candles.")
        complete = received == expected
        status = synthetic_status(available=bool(candles), complete=complete)
        if not complete:
            response.headers["Cache-Control"] = "no-store"
            status = ResponseStatus(**{**status.model_dump(), "completeness": "partial"})
        return make_snapshot(
            candles,
            provider_capabilities.source,
            status,
            request=request,
            provider_id=provider.provider_id,
            calendar_revision=schedule.revision,
        )

    return app


app = create_app(SyntheticProvider())
