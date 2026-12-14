"""Vendor B: flat JSON object whose values carry a unit suffix.

Example::

    {"id": "INV-002", "time": 1717243200, "pac": "3950W",
     "e_day": "12.7kWh", "t_int": "38.2°C", "vdc": "612V"}

Field names are mapped to canonical metric names through ``FIELD_MAP``;
unknown fields are kept verbatim.
"""

from __future__ import annotations

import json

from energy_collector.models import Measurement
from energy_collector.parsers.base import (
    MessageContext,
    ParseError,
    PayloadParser,
    parse_timestamp,
)
from energy_collector.units import UnitError, normalize, split_value_unit

RESERVED = {"id", "time", "ts"}

FIELD_MAP = {
    "pac": "ac_power",
    "pdc": "dc_power",
    "e_day": "energy_today",
    "e_total": "energy_total",
    "t_int": "temperature",
    "vdc": "dc_voltage",
    "vac": "ac_voltage",
    "iac": "ac_current",
    "irr": "irradiance",
}


class FlatKeyValueParser(PayloadParser):
    name = "flat_kv"

    def can_parse(self, payload: bytes) -> bool:
        if payload.lstrip()[:1] != b"{":
            return False
        try:
            doc = json.loads(payload)
        except ValueError:
            return False
        return (
            isinstance(doc, dict)
            and "data" not in doc
            and any(
                isinstance(v, str) and v[:1].isdigit() for k, v in doc.items() if k not in RESERVED
            )
        )

    def parse(self, payload: bytes, ctx: MessageContext) -> list[Measurement]:
        try:
            doc = json.loads(payload)
        except ValueError as exc:
            raise ParseError(f"invalid JSON: {exc}") from exc
        if not isinstance(doc, dict):
            raise ParseError("expected a JSON object")

        device_id = doc.get("id") or ctx.device_id
        if not device_id:
            raise ParseError("device id not found in payload or topic")
        ts = parse_timestamp(doc.get("time", doc.get("ts")), ctx.fallback_time)

        out: list[Measurement] = []
        for key, raw in doc.items():
            if key in RESERVED:
                continue
            try:
                number, unit = split_value_unit(str(raw))
                value, canonical = normalize(number, unit)
            except UnitError as exc:
                raise ParseError(f"{key}: {exc}") from exc
            metric = FIELD_MAP.get(key, key)
            out.append(Measurement(str(device_id), metric, value, canonical, ts, ctx.site_id))
        return out
