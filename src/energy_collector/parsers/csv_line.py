"""Datalogger format: a semicolon separated line, one header-less record.

Layout::

    <device_id>;<timestamp>;<metric>=<value>[unit];<metric>=<value>[unit];...

Example::

    ENV-01;2025-06-01T12:00:00Z;irr=845W/m2;t_amb=27.4C;t_mod=48.1C

Commas are accepted as separators too, as long as they are used consistently.
"""

from __future__ import annotations

from energy_collector.models import Measurement
from energy_collector.parsers.base import (
    MessageContext,
    ParseError,
    PayloadParser,
    parse_timestamp,
)
from energy_collector.units import UnitError, normalize, split_value_unit

ALIASES = {
    "irr": "irradiance",
    "t_amb": "ambient_temperature",
    "t_mod": "module_temperature",
    "rh": "humidity",
    "ws": "wind_speed",
}


class CsvLineParser(PayloadParser):
    name = "csv_line"

    def can_parse(self, payload: bytes) -> bool:
        try:
            text = payload.decode("utf-8").strip()
        except UnicodeDecodeError:
            return False
        return bool(text) and text[0] not in "{[" and "=" in text and (";" in text or "," in text)

    def parse(self, payload: bytes, ctx: MessageContext) -> list[Measurement]:
        try:
            text = payload.decode("utf-8").strip()
        except UnicodeDecodeError as exc:
            raise ParseError("payload is not valid UTF-8") from exc
        sep = ";" if ";" in text else ","
        fields = [f.strip() for f in text.split(sep) if f.strip()]
        if len(fields) < 3:
            raise ParseError("expected '<device>;<timestamp>;<metric>=<value>...'")

        device_id = fields[0] or ctx.device_id
        ts = parse_timestamp(fields[1], ctx.fallback_time)

        out: list[Measurement] = []
        for item in fields[2:]:
            key, eq, raw = item.partition("=")
            if not eq:
                raise ParseError(f"malformed field {item!r}")
            try:
                number, unit = split_value_unit(raw)
                value, canonical = normalize(number, unit)
            except UnitError as exc:
                raise ParseError(f"{key}: {exc}") from exc
            metric = ALIASES.get(key.strip(), key.strip())
            out.append(Measurement(device_id, metric, value, canonical, ts, ctx.site_id))
        return out
