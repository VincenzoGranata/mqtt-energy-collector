"""Vendor A: nested JSON document with explicit value/unit objects.

Example::

    {
      "device": {"serial": "INV-001"},
      "ts": "2025-06-01T12:00:00Z",
      "data": {
        "ac": {"power": {"value": 4.2, "unit": "kW"}},
        "energy": {"today": {"value": 18.4, "unit": "kWh"}},
        "temperature": {"value": 41.5, "unit": "C"}
      }
    }

Nested keys are flattened with ``_`` (``ac.power`` -> ``ac_power``).
"""

from __future__ import annotations

import json
from typing import Any

from energy_collector.models import Measurement
from energy_collector.parsers.base import (
    MessageContext,
    ParseError,
    PayloadParser,
    parse_timestamp,
)
from energy_collector.units import UnitError, normalize


class NestedJsonParser(PayloadParser):
    name = "nested_json"

    def can_parse(self, payload: bytes) -> bool:
        head = payload.lstrip()[:1]
        if head != b"{":
            return False
        try:
            doc = json.loads(payload)
        except ValueError:
            return False
        return isinstance(doc, dict) and isinstance(doc.get("data"), dict)

    def parse(self, payload: bytes, ctx: MessageContext) -> list[Measurement]:
        try:
            doc = json.loads(payload)
        except ValueError as exc:
            raise ParseError(f"invalid JSON: {exc}") from exc
        if not isinstance(doc, dict) or not isinstance(doc.get("data"), dict):
            raise ParseError("missing 'data' object")

        device_id = (doc.get("device") or {}).get("serial") or ctx.device_id
        if not device_id:
            raise ParseError("device id not found in payload or topic")
        ts = parse_timestamp(doc.get("ts"), ctx.fallback_time)

        out: list[Measurement] = []
        for metric, raw_value, raw_unit in self._walk(doc["data"], prefix=""):
            try:
                value, unit = normalize(float(raw_value), raw_unit)
            except (UnitError, TypeError, ValueError) as exc:
                raise ParseError(f"{metric}: {exc}") from exc
            out.append(Measurement(device_id, metric, value, unit, ts, ctx.site_id))
        return out

    def _walk(self, node: dict[str, Any], prefix: str):
        for key, child in node.items():
            name = f"{prefix}_{key}" if prefix else key
            if isinstance(child, dict) and "value" in child:
                yield name, child["value"], str(child.get("unit", ""))
            elif isinstance(child, dict):
                yield from self._walk(child, name)
