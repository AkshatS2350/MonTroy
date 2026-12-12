"""Synthetic-only HTTP gateway for PR-001."""

from datetime import date, timedelta
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from packages.market_data import (
    Interval, ProviderCapabilities, ResponseStatus, Snapshot, make_snapshot,
)
from services.market_gateway.providers import CandleRequest, MarketDataProvider, SyntheticProvider


class HealthResponse(ResponseStatus):
    service: str = "market_gateway"


class CapabilitiesResponse(ResponseStatus):
    provider: ProviderCapabilities


class ErrorResponse(ResponseStatus):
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
        payload = ErrorResponse(**synthetic_status(available=False).model_dump(), detail=detail)
        return JSONResponse(payload.model_dump(mode="json"), status_code=code, headers=headers)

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
        return HealthResponse(**synthetic_status().model_dump())

    @app.get("/capabilities", response_model=CapabilitiesResponse)
    def capabilities() -> CapabilitiesResponse:
        return CapabilitiesResponse(
            **synthetic_status(complete=True).model_dump(), provider=provider.capabilities,
        )

    @app.get("/snapshots", response_model=Snapshot)
    def snapshot(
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
        candles = provider.candles(CandleRequest(instrument_id, exchange, interval, start, end, seed))
        return make_snapshot(
            candles, provider.capabilities.source,
            synthetic_status(available=bool(candles), complete=True),
        )

    return app


app = create_app(SyntheticProvider())
