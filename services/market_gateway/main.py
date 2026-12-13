"""Synthetic-only HTTP gateway for PR-001."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from packages.market_data import (
    CandleRequest, Interval, ProviderCapabilities, ResponseProvenance, ResponseStatus, Snapshot,
    make_snapshot,
)
from services.market_gateway.providers import MarketDataProvider, SyntheticProvider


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
        if not any(
            item.exchange == exchange and interval in item.intervals
            for item in provider.capabilities.exchanges
        ):
            raise HTTPException(422, "Unsupported exchange or interval.")
        request = CandleRequest(
            instrument_id=instrument_id, exchange=exchange, interval=interval,
            start=start, end=end, seed=seed,
        )
        schedule = provider.schedule(request)
        candles = provider.candles(request)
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
            provider.capabilities.source,
            status,
            request=request,
            provider_id=provider.provider_id,
            calendar_revision=schedule.revision,
        )

    return app


app = create_app(SyntheticProvider())
