"""The browser export boundary uses the same parser as replay."""

from fastapi.testclient import TestClient

from packages.strategy_rules import MAX_SPEC_BYTES, parse_strategy_spec, predefined_spec
from services.market_gateway.main import app


def test_editor_assets_and_template_round_trip():
    with TestClient(app) as client:
        page = client.get("/rule-builder")
        assert page.status_code == 200
        for asset in ("editor.js", "editor.css"):
            assert f'/rule-builder/{asset}' in page.text
            assert client.get(f"/rule-builder/{asset}").status_code == 200
        template = predefined_spec("sma_crossover", "DEMO")
        export = client.post("/rule-builder/validate", content=template.model_dump_json())
        assert export.status_code == 200
        assert parse_strategy_spec(export.content) == template


def test_editor_validation_reports_invalid_and_oversized_imports():
    with TestClient(app) as client:
        invalid = client.post("/rule-builder/validate", json={
            "kind": "rules", "instrument_id": "DEMO", "allocation_percent": True,
        })
        assert invalid.status_code == 422
        assert any("allocation_percent" in error for error in invalid.json()["errors"])
        assert client.post("/rule-builder/validate", content=b"{").status_code == 422
        oversized = client.post("/rule-builder/validate", content=b" " * (MAX_SPEC_BYTES + 1))
        assert oversized.status_code == 413
