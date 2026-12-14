"""Transport-agnostic processing pipeline: parse -> store -> alert."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime

from energy_collector.alerts import AlertEngine
from energy_collector.config import Subscription
from energy_collector.models import Measurement
from energy_collector.parsers import MessageContext, ParseError, ParserRegistry
from energy_collector.storage import MeasurementRepository

log = logging.getLogger(__name__)


def topic_matches(pattern: str, topic: str) -> bool:
    """MQTT wildcard matching (``+`` single level, ``#`` multi level)."""
    p_parts, t_parts = pattern.split("/"), topic.split("/")
    for i, p in enumerate(p_parts):
        if p == "#":
            return True
        if i >= len(t_parts) or (p != "+" and p != t_parts[i]):
            return False
    return len(p_parts) == len(t_parts)


def build_context(sub: Subscription, topic: str) -> MessageContext:
    parts = topic.split("/")

    def level(idx: int | None) -> str | None:
        return parts[idx] if idx is not None and idx < len(parts) else None

    return MessageContext(topic, level(sub.site_level), level(sub.device_level),
                          datetime.now(UTC))


@dataclass
class Stats:
    received: int = 0
    stored: int = 0
    rejected: int = 0
    alerts: int = 0
    by_format: dict[str, int] = field(default_factory=dict)


class Pipeline:
    def __init__(
        self,
        subscriptions: list[Subscription],
        repository: MeasurementRepository,
        engine: AlertEngine,
        registry: ParserRegistry | None = None,
    ) -> None:
        self.subscriptions = subscriptions
        self.repository = repository
        self.engine = engine
        self.registry = registry or ParserRegistry()
        self.stats = Stats()

    def handle(self, topic: str, payload: bytes) -> list[Measurement]:
        self.stats.received += 1
        sub = next((s for s in self.subscriptions if topic_matches(s.topic, topic)), None)
        if sub is None:
            log.debug("no subscription matches %s", topic)
            return []
        ctx = build_context(sub, topic)
        try:
            measurements = self.registry.parse(payload, ctx, sub.format)
        except ParseError as exc:
            self.stats.rejected += 1
            log.warning("rejected message on %s: %s", topic, exc)
            return []
        self.stats.by_format[sub.format] = self.stats.by_format.get(sub.format, 0) + 1
        self.stats.stored += self.repository.save_many(measurements)
        self.stats.alerts += len(self.engine.process(measurements))
        return measurements
