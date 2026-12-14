import pytest

from energy_collector.units import UnitError, normalize, split_value_unit


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [
        (4.2, "kW", (4200.0, "W")),
        (500, "W", (500.0, "W")),
        (1.5, "MW", (1_500_000.0, "W")),
        (250, "mW", (0.25, "W")),
        (12.5, "kWh", (12500.0, "Wh")),
        (3, "MWh", (3_000_000.0, "Wh")),
        (21.0, "°C", (21.0, "degC")),
        (212, "F", (100.0, "degC")),
        (300.15, "K", (27.0, "degC")),
        (0.4, "kV", (400.0, "V")),
        (850, "W/m2", (850.0, "W/m2")),
    ],
)
def test_normalize(value, unit, expected):
    got_value, got_unit = normalize(value, unit)
    assert got_unit == expected[1]
    assert got_value == pytest.approx(expected[0])


def test_normalize_rejects_unknown_unit():
    with pytest.raises(UnitError):
        normalize(1.0, "furlong")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("4.2kW", (4.2, "kW")),
        ("23.5 °C", (23.5, "°C")),
        ("-3.1C", (-3.1, "C")),
        ("1e3W", (1000.0, "W")),
        ("612V", (612.0, "V")),
    ],
)
def test_split_value_unit(text, expected):
    assert split_value_unit(text) == expected


def test_split_value_unit_without_number():
    with pytest.raises(UnitError):
        split_value_unit("kW")
