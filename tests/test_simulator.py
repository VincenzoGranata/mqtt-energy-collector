import random
from datetime import UTC, datetime

from energy_collector.parsers import MessageContext, ParserRegistry
from energy_collector.simulator import SimulatedInverter, datalogger_payload, solar_fraction

NOON = datetime(2025, 6, 1, 13, tzinfo=UTC)
NIGHT = datetime(2025, 6, 1, 2, tzinfo=UTC)


def test_solar_curve_shape():
    assert solar_fraction(NIGHT) == 0.0
    assert solar_fraction(NOON) > 0.95
    assert solar_fraction(datetime(2025, 6, 1, 8, tzinfo=UTC)) < solar_fraction(NOON)


def test_simulated_payloads_are_parseable():
    registry = ParserRegistry()
    ctx = MessageContext("t")
    for fmt in ("nested_json", "flat_kv"):
        inv = SimulatedInverter("INV-001", "s", 6000, fmt, random.Random(1))
        payload = inv.payload(inv.step(NOON, 5), NOON)
        assert registry.detect(payload).name == fmt
        metrics = {m.metric: m for m in registry.parse(payload, ctx)}
        assert 0 < metrics["ac_power"].value <= 6000
        assert metrics["ac_power"].unit == "W"
    logger = datalogger_payload("ENV-001", NOON, random.Random(1))
    assert registry.detect(logger).name == "csv_line"


def test_no_power_at_night():
    inv = SimulatedInverter("INV-001", "s", 6000, "flat_kv", random.Random(1))
    assert inv.step(NIGHT, 5)["ac_power_w"] == 0.0
