"""Black-box acceptance tests for the SIM-001 replay entry point."""

from datetime import date, time, timedelta

import pytest
from pydantic import ValidationError

from packages.accounting import AccountConfig, Order
from packages.market_data import CandleRequest, Interval, ResponseStatus, make_snapshot
from packages.simulation import replay
from services.market_gateway.providers import ExchangeCalendar, SyntheticProvider


ACCOUNT = AccountConfig("DEMO", "USD", 2, 100_000)


@pytest.fixture
def dataset():
    # Two adjacent bars on Friday, then two on Monday.
    calendar = ExchangeCalendar("UTC", "USD", time(9, 30), time(9, 40))
    provider = SyntheticProvider({"TEST": calendar})

    def build(*, completeness="complete", availability=None, omit=(), weekend=False, transform=None):
        request = CandleRequest(
            instrument_id="DEMO", exchange="TEST", interval="5m",
            start=date(2026, 1, 3 if weekend else 2),
            end=date(2026, 1, 4 if weekend else 5),
        )
        candles = tuple(c for i, c in enumerate(provider.candles(request)) if i not in omit)
        if transform:
            candles = transform(candles)
        if availability is None:
            availability = "available" if candles else "unavailable"
        return make_snapshot(
            candles, provider.source,
            ResponseStatus(freshness="not_applicable", completeness=completeness,
                           availability=availability, origin="synthetic"),
            request=request, provider_id=provider.provider_id, calendar_revision=calendar.revision,
        )

    return build


def test_strategy_sees_only_the_closed_prefix(dataset):
    snapshot = dataset()
    retained = []

    def decide(now, history, state):
        count = len(retained) + 1
        expected = snapshot.candles[:count]
        assert now == expected[-1].market_timestamp + timedelta(minutes=5)
        assert isinstance(history, tuple)
        assert history == expected
        with pytest.raises(IndexError):
            history[count]
        retained.append(history)

    result = replay(snapshot, decide, account=ACCOUNT)
    assert retained == [snapshot.candles[:i] for i in range(1, 5)]
    assert result.status == "completed"
    assert not result.fills
    assert result.expired_orders == 0


@pytest.mark.parametrize("signal_index", [0, 1, 3], ids=["adjacent", "weekend-gap", "end"])
def test_market_order_uses_first_subsequent_open(dataset, signal_index):
    snapshot = dataset()
    result = replay(snapshot, lambda now, history, state: Order("signal", "buy", 1) if len(history) == signal_index + 1 else None,
                    account=ACCOUNT)
    expected = snapshot.candles[signal_index + 1:signal_index + 2]
    assert all(type(fill.price) is int for fill in result.fills)
    assert [(f.timestamp, f.price) for f in result.fills] == [
        (c.market_timestamp, c.open) for c in expected
    ]
    assert result.expired_orders == (0 if expected else 1)
    assert result.status == "completed"


@pytest.mark.parametrize(("options", "status"), [
    ({"weekend": True}, "no_market_data"),
    ({"completeness": "partial", "omit": (1,)}, "insufficient_data"),
    ({"completeness": "partial", "omit": (0, 1, 2, 3)}, "insufficient_data"),
    ({"completeness": "unknown"}, "insufficient_data"),
    ({"completeness": "unknown", "weekend": True}, "insufficient_data"),
    ({"availability": "unavailable"}, "insufficient_data"),
])
def test_unusable_input_ends_before_first_decision(dataset, options, status):
    def unexpected_decision(now, history, state):
        pytest.fail(f"strategy called at {now} with {len(history)} candles")

    result = replay(dataset(**options), unexpected_decision, account=ACCOUNT)
    assert result.status == status
    assert not result.fills
    assert result.expired_orders == 0


def test_candle_cannot_be_changed_through_retained_history(dataset):
    snapshot = dataset()
    original = snapshot.candles[0].close
    retained = []

    def decide(now, history, state):
        if len(history) == 1:
            retained.append(history)
        else:
            with pytest.raises(ValidationError, match="frozen"):
                retained[0][0].close = original + 1
            assert history[0].close == original

    replay(snapshot, decide, account=ACCOUNT)
    assert snapshot.candles[0].close == original
    assert len(retained[0]) == 1


@pytest.mark.parametrize("transform", [
    lambda rows: (*rows[:2], rows[3], rows[2]),
    lambda rows: (*rows[:3], rows[2]),
    lambda rows: (*rows[:3], rows[3].model_copy(update={
        "market_timestamp": rows[2].market_timestamp + timedelta(minutes=1),
    })),
    lambda rows: (*rows[:3], rows[3].model_copy(update={"instrument_id": "OTHER"})),
    lambda rows: (*rows[:3], rows[3].model_copy(update={"exchange": "OTHER"})),
    lambda rows: (*rows[:3], rows[3].model_copy(update={"interval": Interval.ONE_MINUTE})),
    lambda rows: (*rows[:3], rows[3].model_copy(update={
        "market_timestamp": rows[3].market_timestamp + timedelta(days=1),
        "retrieved_at": rows[3].retrieved_at + timedelta(days=1),
    })),
], ids=["out-of-order", "duplicate", "overlap", "instrument", "exchange", "interval", "date"])
def test_malformed_late_row_rejects_entire_run_before_callbacks(dataset, transform):
    snapshot = dataset(transform=transform)
    with pytest.raises(ValueError):
        replay(snapshot, lambda *_: pytest.fail("callback before snapshot validation"), account=ACCOUNT)
