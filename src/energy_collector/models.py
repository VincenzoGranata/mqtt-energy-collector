"""Canonical domain model shared by every component."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass(frozen=True, slots=True)
class Measurement:
    """A single normalized reading coming from a field device.

    Values are always expressed in canonical units (W, Wh, degC, V, A, %, W/m2)
    so downstream consumers never deal with vendor-specific scaling.
    """

    device_id: str
    metric: str
    value: float
    unit: str
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    site_id: str | None = None

    def __post_init__(self) -> None:
        if self.timestamp.tzinfo is None:
            object.__setattr__(self, "timestamp", self.timestamp.replace(tzinfo=UTC))
