"""Gap-aware stop-market orders with explicit OHLC event ordering."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
import json

import pytest

from packages.accounting import MAX_AMOUNT, AccountConfig, Balances, Order
from packages.market_data import Candle, CandleRequest, ResponseStatus, make_snapshot
from packages.replay_recording import ReplayRecording, record_replay, replay_recording
from packages.simulation import replay


START = datetime(2026, 1, 2, 9, 30, tzinfo=UTC)
ACCOUNT = AccountConfig("DEMO", "USD", 2, 10000)


def dataset(bars, *, scales=None, times=None):
    candles = []
    for i, (opening, high, low, close) in enumerate(bars):
        now = times[i] if times else START + timedelta(minutes=i)
        candles.append(Candle(
            instrument_id="DEMO", exchange="TEST", currency="USD", exchange_timezone="UTC",
            interval="1m", price_scale=scales[i] if scales else 2,
            open=opening, high=high, low=low, close=close, volume=1,
            market_timestamp=now, retrieved_at=now + timedelta(minutes=1),
            source="fixture", adjustment="unadjusted", origin="synthetic",
        ))
    return make_snapshot(tuple(candles), "fixture", ResponseStatus(
        freshness="not_applicable", completeness="complete", origin="synthetic", availability="available",
    ), request=CandleRequest(instrument_id="DEMO", exchange="TEST", interval="1m",
                             start=candles[0].market_timestamp.date(), end=candles[-1].market_timestamp.date()),
        provider_id="fixture", calendar_revision="v1")


def callback(orders):
    return lambda now, history, state: orders.get(len(history))


@pytest.mark.parametrize("bar,price,at_close", [
    ((1200, 1250, 1150, 1200), 1200, False),  # Gap through the 11.00 stop.
    ((1100, 1150, 1050, 1100), 1100, False),  # Opening equality triggers.
    ((1000, 1150, 950, 1050), 1100, True),
    ((1000, 1100, 950, 1050), 1100, True),  # High equality triggers.
])
def test_buy_stop_open_gap_and_intrabar_touch(bar, price, at_close):
    data = dataset([(1000, 2000, 500, 1000), bar])
    result = replay(data, callback({1: Order("entry", "buy", 2, 1100, 2)}), account=ACCOUNT)
    fill, = result.fills
    assert (fill.price, fill.price_scale, fill.gross) == (price, 2, price*2)
    assert fill.timestamp == data.candles[1].market_timestamp + timedelta(minutes=int(at_close))
    assert result.state.balances == Balances(10000 - price*2, 2)


@pytest.mark.parametrize("bar,price,at_close", [
    ((800, 850, 750, 800), 800, False),
    ((900, 950, 850, 900), 900, False),
    ((1000, 1050, 850, 950), 900, True),
    ((1000, 1050, 900, 950), 900, True),
])
def test_sell_stop_gaps_fill_at_open_not_better_stop_price(bar, price, at_close):
    data = dataset([(1000, 1000, 1000, 1000)]*2 + [bar])
    result = replay(data, callback({1: Order("entry", "buy", 2),
                                    2: Order("exit", "sell", 2, 900, 2)}), account=ACCOUNT)
    assert [f.price for f in result.fills] == [1000, price]
    assert result.fills[1].timestamp == data.candles[2].market_timestamp + timedelta(minutes=int(at_close))
    assert result.state.balances == Balances(8000 + price*2)


def test_stop_ignores_submission_bar_and_persists_through_session_gap():
    monday = datetime(2026, 1, 5, 9, 30, tzinfo=UTC)
    data = dataset([(1000, 2000, 500, 1000), (1000, 1050, 950, 1000),
                    (1200, 1200, 1200, 1200)],
                   times=[START, START + timedelta(minutes=1), monday])
    observed = []
    def decide(now, history, state):
        observed.append(state)
        return Order("entry", "buy", 1, 1100, 2) if len(history) == 1 else None
    result = replay(data, decide, account=ACCOUNT)
    assert observed[1].outcomes == ()
    assert observed[1].balances == Balances(10000)
    assert result.fills[0].timestamp == monday
    assert result.fills[0].price == 1200


def test_untriggered_and_final_close_orders_expire_in_submission_order():
    data = dataset([(1000, 1000, 1000, 1000)]*3)
    result = replay(data, callback({1: Order("stop1", "buy", 1, 2000, 2),
                                    2: Order("stop2", "buy", 1, 3000, 2),
                                    3: Order("final", "buy", 1)}), account=ACCOUNT)
    assert not result.fills
    assert result.expired_orders == 3
    assert [o.order.order_id for o in result.state.outcomes] == ["stop1", "stop2", "final"]
    assert all(o.timestamp == START + timedelta(minutes=3) for o in result.state.outcomes)
    assert result.state.balances == Balances(10000)


def test_market_open_precedes_older_intrabar_stop_and_close_view_is_frozen():
    data = dataset([(1000, 1000, 1000, 1000)]*2 + [(1000, 1050, 850, 950)])
    retained = []
    def decide(now, history, state):
        retained.append(state)
        return {1: Order("exit", "sell", 1, 900, 2), 2: Order("entry", "buy", 1)}.get(len(history))
    result = replay(data, decide, account=ACCOUNT)
    assert [f.order.order_id for f in result.fills] == ["entry", "exit"]
    assert [f.timestamp for f in result.fills] == [START + timedelta(minutes=2), START + timedelta(minutes=3)]
    assert result.state.balances == Balances(9900)
    assert retained[0].outcomes == retained[1].outcomes == ()
    assert retained[2].balances == Balances(9900)


def test_simultaneous_touches_use_submission_order_and_oversell_is_atomic():
    bars = [(1000, 1000, 1000, 1000)]*4 + [(1000, 1000, 800, 900)]
    result = replay(dataset(bars), callback({
        1: Order("entry", "buy", 1), 2: Order("first", "sell", 1, 900, 2),
        3: Order("second", "sell", 1, 900, 2),
    }), account=ACCOUNT)
    assert [(o.order.order_id, o.status) for o in result.state.outcomes] == [
        ("entry", "filled"), ("first", "filled"), ("second", "insufficient_holdings"),
    ]
    assert result.state.balances == Balances(9900)


def test_mixed_scales_compare_exactly_and_touch_preserves_stop_quote_scale():
    data = dataset([(1000, 1000, 1000, 1000), (100, 120, 90, 110)], scales=[2, 1])
    result = replay(data, callback({1: Order("entry", "buy", 1, 11005, 3)}), account=ACCOUNT)
    fill, = result.fills
    assert (fill.price, fill.price_scale, fill.gross) == (11005, 3, 1100)
    assert result.state.balances == Balances(8900, 1)


def test_stop_touch_applies_slippage_and_fee_once():
    data = dataset([(1000, 1000, 1000, 1000), (1000, 1200, 950, 1100)])
    result = replay(data, callback({1: Order("entry", "buy", 2, 1100, 2)}),
                    account=replace(ACCOUNT, fee=2, slippage_bps=25))
    fill, = result.fills
    assert (fill.price, fill.gross, fill.fee) == (1103, 2206, 2)
    assert result.state.balances == Balances(7792, 2, 2)


def test_rejected_trigger_is_terminal_and_never_charges_a_fee():
    bars = [(1000, 1200, 950, 1000)]*4
    result = replay(dataset(bars), callback({1: Order("entry", "buy", 20, 1100, 2)}),
                    account=replace(ACCOUNT, fee=2))
    assert len(result.state.outcomes) == 1
    assert result.state.outcomes[0].status == "insufficient_cash"
    assert result.state.balances == Balances(10000)
    assert result.expired_orders == 0


def test_intrabar_range_error_preserves_earlier_open_fill_and_skips_close_callback():
    data = dataset([(1, 1, 1, 1)]*2 + [(1, MAX_AMOUNT, 1, 1)], scales=[0]*3)
    count = []
    def decide(now, history, state):
        count.append(len(history))
        return {1: Order("stop", "buy", 2, MAX_AMOUNT, 0), 2: Order("entry", "buy", 1)}.get(len(history))
    result = replay(data, decide, account=AccountConfig("DEMO", "USD", 0, MAX_AMOUNT))
    assert result.status == "range_error"
    assert result.error_time == START + timedelta(minutes=3)
    assert result.error_phase == "settlement"
    assert count == [1, 2]
    assert [f.order.order_id for f in result.fills] == ["entry"]
    assert result.state.balances == Balances(MAX_AMOUNT - 1, 1)


@pytest.mark.parametrize("changes", [
    {"stop_price": True}, {"stop_price": -1}, {"stop_price": 1.5},
    {"stop_price": MAX_AMOUNT + 1}, {"stop_price": "100"},
    {"stop_price": 100, "stop_price_scale": True},
    {"stop_price": 100, "stop_price_scale": -1},
    {"stop_price": 100, "stop_price_scale": 10},
    {"stop_price_scale": 2},
])
def test_invalid_stop_contract_rejected(changes):
    with pytest.raises(ValueError, match="stop_price"):
        Order("entry", "buy", 1, **changes)


def test_invalid_quantity_is_rejected_at_submission_not_at_trigger():
    data = dataset([(1000, 1000, 1000, 1000)]*2)
    result = replay(data, callback({1: Order("entry", "buy", True, 2000, 2)}), account=ACCOUNT)
    outcome, = result.state.outcomes
    assert outcome.status == "invalid_quantity"
    assert outcome.timestamp == START + timedelta(minutes=1)
    assert result.expired_orders == 0


def test_duplicate_id_does_not_replace_waiting_stop():
    data = dataset([(1000, 1000, 1000, 1000)]*2 + [(2000, 2000, 2000, 2000)])
    orders = {1: Order("entry", "buy", 1, 2000, 2), 2: Order("entry", "buy", 5)}
    saved = record_replay(data, callback(orders), account=ACCOUNT)
    result = replay_recording(data, ReplayRecording.model_validate_json(saved.model_dump_json()))
    assert [o.status for o in result.state.outcomes] == ["duplicate_order_id", "filled"]
    assert result.fills[0].order == orders[1]
    assert result.state.balances == Balances(8000, 1)


def test_submission_close_cannot_use_its_own_range_to_trigger():
    data = dataset([(1000, 2000, 500, 1000)])
    result = replay(data, callback({1: Order("entry", "buy", 1, 1100, 2)}), account=ACCOUNT)
    assert not result.fills
    assert result.expired_orders == 1


def test_open_ties_use_submission_order_without_reserving_cash():
    data = dataset([(1000, 1000, 1000, 1000)]*2 + [(1200, 1200, 1200, 1200)])
    result = replay(data, callback({1: Order("stop", "buy", 8, 1100, 2),
                                    2: Order("market", "buy", 1)}), account=ACCOUNT)
    assert [(o.order.order_id, o.status) for o in result.state.outcomes] == [
        ("stop", "filled"), ("market", "insufficient_cash"),
    ]
    assert result.state.balances == Balances(400, 8)


def test_zero_stop_quote_is_a_genuine_zero_price_sale():
    data = dataset([(1000, 1000, 1000, 1000)]*2 + [(1000, 1000, 0, 900)])
    result = replay(data, callback({1: Order("entry", "buy", 1),
                                    2: Order("exit", "sell", 1, 0, 2)}),
                    account=replace(ACCOUNT, fee=2))
    assert [f.price for f in result.fills] == [1000, 0]
    assert result.state.balances == Balances(8996, 0, 4)


def test_recorded_untriggered_stop_expires_and_changed_trigger_fails_verification():
    data = dataset([(1000, 1200, 900, 1000)]*3)
    saved = record_replay(data, callback({1: Order("entry", "buy", 1, 2000, 2)}), account=ACCOUNT)
    restored = ReplayRecording.model_validate_json(saved.model_dump_json())
    assert replay_recording(data, restored).expired_orders == 1
    changed_order = restored.steps[0].order.model_copy(update={"stop_price": 1100})
    changed = restored.model_copy(update={"steps": (
        restored.steps[0].model_copy(update={"order": changed_order}),
    ) + restored.steps[1:]})
    with pytest.raises(ValueError, match="financial result"):
        replay_recording(data, changed)


def test_stop_recording_round_trip_and_legacy_version_guard():
    data = dataset([(1000, 1000, 1000, 1000), (1000, 1200, 950, 1100)])
    saved = record_replay(data, callback({1: Order("entry", "buy", 2, 1100, 2)}), account=ACCOUNT)
    assert (saved.schema_version, saved.engine_version) == ("1.3", "replay-1.3")
    restored = ReplayRecording.model_validate_json(saved.model_dump_json())
    assert replay_recording(data, restored).state.balances == Balances(7800, 2)
    result_payload = json.loads(saved.result_json)
    assert result_payload["fills"][0]["order"]["stop_price"] == 1100
    legacy = json.loads(saved.model_dump_json())
    legacy.update(schema_version="1.2", engine_version="replay-1.2")
    for name in ("max_order_quantity", "max_pending_orders", "max_position_units"):
        del legacy["account"][name]
    assert replay_recording(data, ReplayRecording.model_validate(legacy)).state.balances == Balances(7800, 2)
    for version in ("1.0", "1.1"):
        with pytest.raises(ValueError, match="require replay-1.2"):
            replay_recording(data, saved.model_copy(update={
                "schema_version": version, "engine_version": f"replay-{version}",
            }))


@pytest.mark.parametrize("version,bps", [("1.0", 0), ("1.1", 25)])
def test_old_market_recording_order_shape_and_bytes_still_play(version, bps):
    data = dataset([(1000, 1000, 1000, 1000)]*2)
    saved = record_replay(data, callback({1: Order("entry", "buy", 1)}),
                          account=replace(ACCOUNT, slippage_bps=bps))
    payload = json.loads(saved.model_dump_json())
    payload.update(schema_version=version, engine_version=f"replay-{version}")
    for step in payload["steps"]:
        if step["order"] is not None:
            del step["order"]["stop_price"]
            del step["order"]["stop_price_scale"]
    if version == "1.0":
        del payload["account"]["slippage_bps"]
    expected_price = 1000 if bps == 0 else 1003
    order = {"order_id": "entry", "side": "buy", "quantity": 1}
    expected = {
        "status": "completed", "error_phase": None, "error_time": None,
        "state": {"balances": {"cash": 10000 - expected_price, "holdings": 1, "fees": 0},
                  "equity": 11000 - expected_price,
                  "outcomes": [{"order": order, "timestamp": "2026-01-02T09:31:00+00:00", "status": "filled"}]},
        "fills": [{"order": order, "timestamp": "2026-01-02T09:31:00+00:00", "price": expected_price,
                   "price_scale": 2, "gross": expected_price, "fee": 0}],
    }
    payload["result_json"] = json.dumps(expected, sort_keys=True, separators=(",", ":"))
    restored = ReplayRecording.model_validate_json(json.dumps(payload))
    assert replay_recording(data, restored).state.balances == Balances(10000 - expected_price, 1)


@pytest.mark.parametrize("value", [True, -1, 1.5, MAX_AMOUNT + 1])
def test_risk_configuration_rejects_nonportable_limits(value):
    with pytest.raises(ValueError, match="max_order_quantity"):
        replace(ACCOUNT, max_order_quantity=value)


def test_submission_limit_precedence_and_slot_reuse():
    data = dataset([(1000, 1000, 1000, 1000)]*4 + [(1100, 1100, 1100, 1100)]*2)
    config = replace(ACCOUNT, fee=2, max_pending_orders=1, max_order_quantity=2)
    result = replay(data, callback({
        1: Order("stop", "buy", 2, 1100, 2), 2: Order("large", "buy", 3),
        3: Order("full", "buy", 1), 4: Order("large", "buy", 1), 5: Order("exit", "sell", 2),
    }), account=config)
    assert [o.status for o in result.state.outcomes] == [
        "order_quantity_limit", "pending_order_limit", "duplicate_order_id", "filled", "filled",
    ]
    assert result.state.balances == Balances(9996, 0, 4)


def test_position_limit_checks_holdings_at_execution_and_round_trips():
    data = dataset([(1000, 1000, 1000, 1000)]*3 + [(1100, 1100, 1100, 1100)])
    config = replace(ACCOUNT, fee=2, max_position_units=2)
    saved = record_replay(data, callback({
        1: Order("stop", "buy", 1, 1100, 2), 2: Order("entry", "buy", 2),
    }), account=config)
    restored = ReplayRecording.model_validate_json(saved.model_dump_json())
    result = replay_recording(data, restored)
    assert [o.status for o in result.state.outcomes] == ["filled", "position_limit"]
    assert result.state.balances == Balances(7998, 2, 2)
    with pytest.raises(ValueError, match="Risk limits require"):
        replay_recording(data, restored.model_copy(update={"schema_version": "1.2", "engine_version": "replay-1.2"}))
