"""Alert engine: evaluates rules and publishes alerts to subscribed notifiers."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import UTC, datetime

from energy_collector.alerts.notifiers import Notifier
from energy_collector.alerts.rules import Alert, AlertRule
from energy_collector.models import Measurement

log = logging.getLogger(__name__)


class AlertEngine:
    """Subject in the Observer pattern; notifiers subscribe to receive alerts."""

    def __init__(self, rules: Iterable[AlertRule] = ()) -> None:
        self.rules: list[AlertRule] = list(rules)
        self._observers: list[Notifier] = []

    def subscribe(self, notifier: Notifier) -> None:
        self._observers.append(notifier)

    def unsubscribe(self, notifier: Notifier) -> None:
        self._observers.remove(notifier)

    def process(self, measurements: Iterable[Measurement]) -> list[Alert]:
        alerts = [
            alert
            for m in measurements
            for rule in self.rules
            if (alert := rule.evaluate(m)) is not None
        ]
        self._publish(alerts)
        return alerts

    def tick(self, now: datetime | None = None) -> list[Alert]:
        now = now or datetime.now(UTC)
        alerts = [a for rule in self.rules for a in rule.tick(now)]
        self._publish(alerts)
        return alerts

    def _publish(self, alerts: list[Alert]) -> None:
        for alert in alerts:
            for observer in self._observers:
                try:
                    observer.notify(alert)
                except Exception:  # a broken notifier must not stop the pipeline
                    log.exception("notifier %s failed", type(observer).__name__)
