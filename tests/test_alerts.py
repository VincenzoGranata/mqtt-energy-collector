import json
from datetime import UTC, datetime, timedelta

import pytest

from energy_collector.alerts import (
    Alert,
    AlertEngine,
    HeartbeatRule,
    Notifier,
    RateOfChangeRule,
    Severity,
    ThresholdRule,
    WebhookNotifier,
    build_notifier,
    build_rule,
)
from energy_collector.models import Measurement

T0 = datetime(2025, 6, 1, 12, tzinfo=UTC)


def m(value, metric="temperature", offset_s=0, device="INV-1", unit="degC"):
    return Measurement(device, metric, value, unit, T0 + timedelta(seconds=offset_s))


class Collect(Notifier):
    def __init__(self):
        self.alerts: list[Alert] = []

    def notify(self, alert):
        self.alerts.append(alert)


def test_threshold_fires_once_and_resolves():
    rule = ThresholdRule("overtemp", metric="temperature", max=70)
    assert rule.evaluate(m(65)) is None
    alert = rule.evaluate(m(75))
    assert alert and alert.severity is Severity.WARNING and not alert.resolved
    assert rule.evaluate(m(80)) is None  # still breached, no duplicate
    resolved = rule.evaluate(m(60))
    assert resolved and resolved.resolved


def test_threshold_min_and_device_filter():
    rule = ThresholdRule("low", metric="temperature", min=0, device="INV-*")
    assert rule.evaluate(m(-5, device="ENV-1")) is None
    assert rule.evaluate(m(-5)) is not None


def test_threshold_requires_bound():
    with pytest.raises(ValueError):
        ThresholdRule("bad", metric="x")


def test_rate_of_change():
    rule = RateOfChangeRule("ramp", metric="ac_power", max_per_minute=1000)
    assert rule.evaluate(m(1000, "ac_power", 0, unit="W")) is None
    assert rule.evaluate(m(1500, "ac_power", 60, unit="W")) is None  # 500 W/min
    alert = rule.evaluate(m(4500, "ac_power", 120, unit="W"))  # 3000 W/min
    assert alert and "+3000.0W/min" in alert.message
    assert rule.evaluate(m(4600, "ac_power", 180, unit="W")).resolved


def test_rate_of_change_ignores_out_of_order():
    rule = RateOfChangeRule("ramp", metric="ac_power", max_per_minute=1)
    rule.evaluate(m(0, "ac_power", 60))
    assert rule.evaluate(m(999, "ac_power", 0)) is None


def test_heartbeat_timeout_and_recovery():
    rule = HeartbeatRule("offline", timeout_s=300)
    rule.seen("INV-1", T0)
    assert rule.tick(T0 + timedelta(seconds=200)) == []
    alerts = rule.tick(T0 + timedelta(seconds=301))
    assert len(alerts) == 1 and alerts[0].severity is Severity.CRITICAL
    assert rule.tick(T0 + timedelta(seconds=900)) == []  # no repeat
    back = rule.evaluate(m(20))
    assert back and back.resolved


def test_engine_notifies_observers_and_survives_broken_ones():
    class Broken(Notifier):
        def notify(self, alert):
            raise RuntimeError("boom")

    sink = Collect()
    engine = AlertEngine([ThresholdRule("hot", metric="temperature", max=50)])
    engine.subscribe(Broken())
    engine.subscribe(sink)
    engine.process([m(40), m(60)])
    assert [a.rule for a in sink.alerts] == ["hot"]


def test_engine_tick_runs_heartbeat():
    hb = HeartbeatRule("offline", timeout_s=10)
    hb.seen("INV-9", T0)
    sink = Collect()
    engine = AlertEngine([hb])
    engine.subscribe(sink)
    engine.tick(T0 + timedelta(seconds=11))
    assert sink.alerts[0].device_id == "INV-9"


def test_build_rule_from_config():
    rule = build_rule({"type": "threshold", "name": "t", "metric": "x", "max": 1,
                       "severity": "critical"})
    assert isinstance(rule, ThresholdRule) and rule.severity is Severity.CRITICAL
    with pytest.raises(ValueError):
        build_rule({"type": "nope", "name": "x"})


def test_webhook_payload_and_factory():
    alert = Alert("hot", "INV-1", Severity.CRITICAL, "too hot", "temperature", 90.0, T0)
    body = json.loads(WebhookNotifier.payload(alert))
    assert body["severity"] == "critical"
    assert body["timestamp"] == "2025-06-01T12:00:00+00:00"
    assert isinstance(build_notifier({"type": "webhook", "url": "http://x"}), WebhookNotifier)
    with pytest.raises(ValueError):
        build_notifier({"type": "pager"})


def test_webhook_failure_is_swallowed():
    WebhookNotifier("http://127.0.0.1:9/unreachable", timeout=0.5).notify(
        Alert("r", "d", Severity.INFO, "msg")
    )
