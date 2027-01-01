"""Exercise the real Compose HTTP boundary, not just its status codes."""

import argparse
import hashlib

import httpx

from packages.market_data import Snapshot, canonical_json


def check(base_url: str) -> None:
    query = dict(instrument_id="DEMO", exchange="XNYS", interval="15m",
                 start="2026-01-02", end="2026-01-02", seed=42)
    with httpx.Client(base_url=base_url, timeout=15) as client:
        health = client.get("/health")
        health.raise_for_status()
        assert health.json()["service"] == "market_gateway"
        assert health.json()["availability"] == "available"
        capabilities = client.get("/capabilities")
        capabilities.raise_for_status()
        assert any(row["exchange"] == "XNYS" and "15m" in row["intervals"]
                   for row in capabilities.json()["provider"]["exchanges"])
        response = client.get("/snapshots", params=query)
        response.raise_for_status()
        payload = response.json()
        snapshot = Snapshot.model_validate(payload)
        assert snapshot.request.model_dump(mode="json") == query
        assert snapshot.origin == "synthetic" and snapshot.completeness == "complete"
        assert len(snapshot.candles) == 26
        assert all(c.instrument_id == "DEMO" and c.exchange == "XNYS" for c in snapshot.candles)
        assert all(a.market_timestamp < b.market_timestamp
                   for a, b in zip(snapshot.candles, snapshot.candles[1:]))
        checksum = payload.pop("checksum")
        assert hashlib.sha256(canonical_json(payload)).hexdigest() == checksum
        repeat = client.get("/snapshots", params=query)
        repeat.raise_for_status()
        assert repeat.content == response.content
        empty_query = {**query, "start": "2026-01-01", "end": "2026-01-01"}
        empty_response = client.get("/snapshots", params=empty_query)
        empty_response.raise_for_status()
        empty = Snapshot.model_validate_json(empty_response.content)
        assert empty.completeness == "complete" and empty.availability == "unavailable"
        assert not empty.candles and empty.market_timestamp is empty.retrieved_at is None
        assert client.get("/snapshots", params=empty_query).content == empty_response.content
        bad = client.get("/snapshots", params={**query, "exchange": "UNKNOWN"})
        assert bad.status_code == 422 and bad.headers["Cache-Control"] == "no-store"
    print("Gateway HTTP contract passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    check(parser.parse_args().base_url)
