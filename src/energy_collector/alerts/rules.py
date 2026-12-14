"""Alert rules.

Rules are small stateful objects. :meth:`AlertRule.evaluate` is called for
every incoming measurement, :meth:`AlertRule.tick` periodically (for rules
that fire on the *absence* of data, such as heartbeat timeouts).
"""

from __future__ import annotations

import fnmatch
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from energy_collector.models import Measurement


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass(frozen=True, slots=True)
class Alert:
    rule: str
    device_id: str
    severity: Severity
    message: str
    metric: str | None = None
    value: float | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    resolved: bool = False


class AlertRule(ABC):
    def __init__(self, name: str, device: str = "*", severity: Severity = Severity.WARNING):
        self.name = name
        self.device_pattern = device
        self.severity = Severity(severity)

    def matches_device(self, device_id: str) -> bool:
        return fnmatch.fnmatchcase(device_id, self.device_pattern)

    @abstractmethod
    def evaluate(self, m: Measurement) -> Alert | None: ...

    def tick(self, now: datetime) -> list[Alert]:
        return []


class _EdgeTriggered(AlertRule):
    """Emit once when a condition becomes true, and a resolution when it clears."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._active: set[tuple[str, str]] = set()

    def _transition(self, m: Measurement, breached: bool, message: str) -> Alert | None:
        key = (m.device_id, m.metric)
        if breached and key not in self._active:
            self._active.add(key)
            return Alert(
                self.name, m.device_id, self.severity, message, m.metric, m.value, m.timestamp
            )
        if not breached and key in self._active:
            self._active.discard(key)
            return Alert(
                self.name,
                m.device_id,
                Severity.INFO,
                f"{self.name} resolved",
                m.metric,
                m.value,
                m.timestamp,
                resolved=True,
            )
        return None


class ThresholdRule(_EdgeTriggered):
    """Fires when a metric leaves the ``[min, max]`` band."""

    def __init__(
        self, name: str, metric: str, min: float | None = None, max: float | None = None, **kwargs
    ) -> None:
        super().__init__(name, **kwargs)
        if min is None and max is None:
            raise ValueError(f"rule {name!r}: threshold needs min and/or max")
        self.metric, self.min, self.max = metric, min, max

    def evaluate(self, m: Measurement) -> Alert | None:
        if m.metric != self.metric or not self.matches_device(m.device_id):
            return None
        too_low = self.min is not None and m.value < self.min
        too_high = self.max is not None and m.value > self.max
        bound = f"< {self.min}" if too_low else f"> {self.max}"
        msg = f"{m.device_id} {m.metric}={m.value:g}{m.unit} {bound}"
        return self._transition(m, too_low or too_high, msg)


class RateOfChangeRule(_EdgeTriggered):
    """Fires when ``|dv/dt|`` exceeds ``max_per_minute``."""

    def __init__(self, name: str, metric: str, max_per_minute: float, **kwargs) -> None:
        super().__init__(name, **kwargs)
        self.metric, self.max_per_minute = metric, abs(max_per_minute)
        self._last: dict[str, Measurement] = {}

    def evaluate(self, m: Measurement) -> Alert | None:
        if m.metric != self.metric or not self.matches_device(m.device_id):
            return None
        prev = self._last.get(m.device_id)
        self._last[m.device_id] = m
        if prev is None:
            return None
        minutes = (m.timestamp - prev.timestamp).total_seconds() / 60.0
        if minutes <= 0:
            return None
        rate = (m.value - prev.value) / minutes
        msg = f"{m.device_id} {m.metric} changing at {rate:+.1f}{m.unit}/min"
        return self._transition(m, abs(rate) > self.max_per_minute, msg)


class HeartbeatRule(AlertRule):
    """Fires when a device has not reported anything for ``timeout_s`` seconds."""

    def __init__(self, name: str, timeout_s: float, **kwargs) -> None:
        kwargs.setdefault("severity", Severity.CRITICAL)
        super().__init__(name, **kwargs)
        self.timeout = timedelta(seconds=timeout_s)
        self._last_seen: dict[str, datetime] = {}
        self._offline: set[str] = set()

    def evaluate(self, m: Measurement) -> Alert | None:
        if not self.matches_device(m.device_id):
            return None
        self._last_seen[m.device_id] = datetime.now(UTC)
        if m.device_id in self._offline:
            self._offline.discard(m.device_id)
            return Alert(
                self.name, m.device_id, Severity.INFO, f"{m.device_id} back online", resolved=True
            )
        return None

    def seen(self, device_id: str, at: datetime) -> None:
        """Record activity explicitly (handy for tests and replay)."""
        self._last_seen[device_id] = at

    def tick(self, now: datetime) -> list[Alert]:
        alerts = []
        for device, last in self._last_seen.items():
            if device not in self._offline and now - last > self.timeout:
                self._offline.add(device)
                silent = int((now - last).total_seconds())
                alerts.append(
                    Alert(
                        self.name,
                        device,
                        self.severity,
                        f"{device} offline, no data for {silent}s",
                        timestamp=now,
                    )
                )
        return alerts


RULE_TYPES: dict[str, type[AlertRule]] = {
    "threshold": ThresholdRule,
    "rate_of_change": RateOfChangeRule,
    "heartbeat": HeartbeatRule,
}


def build_rule(spec: dict) -> AlertRule:
    """Instantiate a rule from a config dict (``{"type": "threshold", ...}``)."""
    spec = dict(spec)
    kind = spec.pop("type", None)
    if kind not in RULE_TYPES:
        raise ValueError(f"unknown rule type {kind!r}; expected one of {sorted(RULE_TYPES)}")
    return RULE_TYPES[kind](**spec)
