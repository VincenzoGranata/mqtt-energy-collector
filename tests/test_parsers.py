from datetime import UTC, datetime

import pytest

from energy_collector.parsers import (
    CsvLineParser,
    FlatKeyValueParser,
    MessageContext,
    NestedJsonParser,
    ParseError,
    ParserRegistry,
)

CTX = MessageContext(topic="site/s1/inverter/INV-T/telemetry", site_id="s1", device_id="INV-T")

NESTED = b"""{
  "device": {"serial": "INV-001"},
  "ts": "2025-06-01T12:00:00Z",
  "data": {
    "ac": {"power": {"value": 4.2, "unit": "kW"}},
    "energy": {"today": {"value": 18.4, "unit": "kWh"}},
    "temperature": {"value": 41.5, "unit": "C"}
  }
}"""

FLAT = (
    b'{"id": "INV-002", "time": 1748779200, "pac": "3950W", '
    b'"e_day": "12.7kWh", "t_int": "38.2\xc2\xb0C"}'
)

CSV = b"ENV-01;2025-06-01T12:00:00Z;irr=845W/m2;t_amb=27.4C;t_mod=48.1C"


def as_dict(measurements):
    return {m.metric: (m.value, m.unit) for m in measurements}


def test_nested_json():
    ms = NestedJsonParser().parse(NESTED, CTX)
    assert as_dict(ms) == {
        "ac_power": (4200.0, "W"),
        "energy_today": (18400.0, "Wh"),
        "temperature": (41.5, "degC"),
    }
    assert {m.device_id for m in ms} == {"INV-001"}
    assert ms[0].timestamp == datetime(2025, 6, 1, 12, tzinfo=UTC)
    assert ms[0].site_id == "s1"


def test_nested_json_falls_back_to_topic_device():
    ms = NestedJsonParser().parse(b'{"data": {"p": {"value": 1, "unit": "W"}}}', CTX)
    assert ms[0].device_id == "INV-T"


def test_flat_kv():
    ms = FlatKeyValueParser().parse(FLAT, CTX)
    assert as_dict(ms) == {
        "ac_power": (3950.0, "W"),
        "energy_today": (12700.0, "Wh"),
        "temperature": (38.2, "degC"),
    }
    assert ms[0].timestamp == datetime(2025, 6, 1, 12, tzinfo=UTC)


def test_csv_line():
    ms = CsvLineParser().parse(CSV, CTX)
    assert as_dict(ms) == {
        "irradiance": (845.0, "W/m2"),
        "ambient_temperature": (27.4, "degC"),
        "module_temperature": (48.1, "degC"),
    }
    assert ms[0].device_id == "ENV-01"


def test_csv_line_with_commas_and_epoch_ms():
    ms = CsvLineParser().parse(b"ENV-02,1748779200000,t_amb=80.6F", CTX)
    assert ms[0].value == pytest.approx(27.0)
    assert ms[0].timestamp == datetime(2025, 6, 1, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("payload", "expected"),
    [(NESTED, "nested_json"), (FLAT, "flat_kv"), (CSV, "csv_line")],
)
def test_registry_detects_format(payload, expected):
    assert ParserRegistry().detect(payload).name == expected


def test_registry_explicit_format():
    ms = ParserRegistry().parse(CSV, CTX, fmt="csv_line")
    assert len(ms) == 3


@pytest.mark.parametrize(
    "payload",
    [b"not a payload", b"[1,2,3]", b"", b"\xff\xfe"],
)
def test_registry_rejects_garbage(payload):
    with pytest.raises(ParseError):
        ParserRegistry().parse(payload, CTX)


@pytest.mark.parametrize(
    ("parser", "payload"),
    [
        (NestedJsonParser(), b'{"data": {"p": {"value": 1, "unit": "parsec"}}}'),
        (NestedJsonParser(), b"{broken"),
        (FlatKeyValueParser(), b'{"id": "x", "pac": "abc"}'),
        (CsvLineParser(), b"ENV;2025-06-01T12:00:00Z;irr845"),
        (CsvLineParser(), b"ENV;not-a-date;irr=1W/m2"),
    ],
)
def test_malformed_payloads(parser, payload):
    with pytest.raises(ParseError):
        parser.parse(payload, CTX)
