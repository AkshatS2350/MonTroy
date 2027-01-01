"""Serve the rule editor and validate exports with the execution contract."""

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError

from packages.strategy_rules import MAX_SPEC_BYTES, parse_strategy_spec


router = APIRouter(prefix="/rule-builder", include_in_schema=False)
ASSETS = Path(__file__).with_name("rule_builder_assets")


@router.get("")
def editor():
    return FileResponse(ASSETS / "index.html", headers={
        "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
    })


@router.get("/editor.js")
def editor_script():
    return FileResponse(ASSETS / "editor.js", media_type="text/javascript")


@router.get("/editor.css")
def editor_styles():
    return FileResponse(ASSETS / "editor.css", media_type="text/css")


@router.post("/validate")
async def validate_spec(request: Request):
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > MAX_SPEC_BYTES:
            return JSONResponse({"errors": ["Strategy JSON must be 64 KiB or less."]}, status_code=413)
        content.extend(chunk)
    try:
        spec = parse_strategy_spec(bytes(content))
    except ValidationError as exc:
        errors = [f"{'.'.join(map(str, error['loc'])) or 'Strategy'}: {error['msg']}"
                  for error in exc.errors(include_input=False, include_url=False)[:10]]
        return JSONResponse({"errors": errors}, status_code=422)
    return JSONResponse(spec.model_dump(mode="json"))
