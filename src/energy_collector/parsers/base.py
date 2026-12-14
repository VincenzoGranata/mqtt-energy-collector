"""Parser strategy interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime

from energy_collector.models import Measurement


class ParseError(ValueError):
    """Raised when a payload cannot be decoded by a parser."""


@dataclass(frozen=True, slots=True)
class MessageContext:
    """Information derived from the MQTT topic, available to every parser."""

    topic: str
    site_id: str | None = None
    device_id: str | None = None
    received_at: datetime | None = None

    @property
    def fallback_time(self) -> datetime:
        return self.received_at or datetime.now(UTC)


class PayloadParser(ABC):
    """Strategy that turns a raw payload into canonical measurements."""

    #: Short identifier used in configuration files.
    name: str = ""

    @abstractmethod
    def can_parse(self, payload: bytes) -> bool:
        """Cheap sniffing check used for automatic format detection."""

    @abstractmethod
    def parse(self, payload: bytes, ctx: MessageContext) -> list[Measurement]:
        """Decode ``payload``; raise :class:`ParseError` on malformed input."""


def parse_timestamp(value: object, fallback: datetime) -> datetime:
    """Accept epoch seconds/milliseconds or ISO-8601 strings."""
    if value is None or value == "":
        return fallback
    if isinstance(value, int | float):
        seconds = value / 1000.0 if value > 1e11 else float(value)
        return datetime.fromtimestamp(seconds, tz=UTC)
    if isinstance(value, str):
        text = value.strip()
        if text.replace(".", "", 1).isdigit():
            return parse_timestamp(float(text), fallback)
        try:
            ts = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ParseError(f"invalid timestamp {value!r}") from exc
        return ts if ts.tzinfo else ts.replace(tzinfo=UTC)
    raise ParseError(f"unsupported timestamp type {type(value).__name__}")
