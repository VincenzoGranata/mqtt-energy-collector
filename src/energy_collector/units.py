"""Unit normalization helpers.

Every metric is converted to a canonical unit before storage:

========  ==========  =============================
Quantity  Canonical   Accepted input units
========  ==========  =============================
power     W           mW, W, kW, MW
energy    Wh          Wh, kWh, MWh
temp      degC        C, degC, °C, F, degF, °F, K
voltage   V           mV, V, kV
current   A           mA, A
========  ==========  =============================
"""

from __future__ import annotations

from collections.abc import Callable

CANONICAL_UNITS = {"W", "Wh", "degC", "V", "A", "%", "W/m2", "Hz", "var"}

_SCALE: dict[str, tuple[str, float]] = {
    "mw": ("W", 1e-3),
    "w": ("W", 1.0),
    "kw": ("W", 1e3),
    "wh": ("Wh", 1.0),
    "kwh": ("Wh", 1e3),
    "mwh": ("Wh", 1e6),
    "mv": ("V", 1e-3),
    "v": ("V", 1.0),
    "kv": ("V", 1e3),
    "ma": ("A", 1e-3),
    "a": ("A", 1.0),
    "%": ("%", 1.0),
    "pct": ("%", 1.0),
    "w/m2": ("W/m2", 1.0),
    "w/m²": ("W/m2", 1.0),
    "hz": ("Hz", 1.0),
    "var": ("var", 1.0),
    "kvar": ("var", 1e3),
}

# Units where case matters (mW vs MW).
_CASE_SENSITIVE: dict[str, tuple[str, float]] = {
    "mW": ("W", 1e-3),
    "MW": ("W", 1e6),
}

_TEMPERATURE: dict[str, Callable[[float], float]] = {
    "c": lambda v: v,
    "degc": lambda v: v,
    "°c": lambda v: v,
    "celsius": lambda v: v,
    "f": lambda v: (v - 32.0) * 5.0 / 9.0,
    "degf": lambda v: (v - 32.0) * 5.0 / 9.0,
    "°f": lambda v: (v - 32.0) * 5.0 / 9.0,
    "k": lambda v: v - 273.15,
}


class UnitError(ValueError):
    """Raised when a unit cannot be mapped to a canonical one."""


def normalize(value: float, unit: str) -> tuple[float, str]:
    """Return ``(value, unit)`` converted to the canonical unit."""
    raw = unit.strip()
    if raw in _CASE_SENSITIVE:
        target, factor = _CASE_SENSITIVE[raw]
        return value * factor, target
    key = raw.lower()
    if key in _TEMPERATURE:
        return round(_TEMPERATURE[key](value), 6), "degC"
    if key in _SCALE:
        target, factor = _SCALE[key]
        return value * factor, target
    raise UnitError(f"unsupported unit: {unit!r}")


def split_value_unit(text: str) -> tuple[float, str]:
    """Split strings such as ``"4.2kW"`` or ``"23.5 °C"`` into number and unit."""
    s = text.strip()
    i = 0
    while i < len(s) and (s[i].isdigit() or s[i] in "+-.eE"):
        # Stop at 'e' if it is not followed by a digit/sign (e.g. no exponent).
        if s[i] in "eE" and (i + 1 >= len(s) or not (s[i + 1].isdigit() or s[i + 1] in "+-")):
            break
        i += 1
    number, unit = s[:i], s[i:].strip()
    if not number:
        raise UnitError(f"no numeric value in {text!r}")
    try:
        return float(number), unit
    except ValueError as exc:
        raise UnitError(f"invalid number in {text!r}") from exc
