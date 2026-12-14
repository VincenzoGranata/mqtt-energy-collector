"""Notifiers: observers that receive alerts from the engine."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import asdict

from energy_collector.alerts.rules import Alert, Severity

log = logging.getLogger("energy_collector.alerts")

_LEVELS = {
    Severity.INFO: logging.INFO,
    Severity.WARNING: logging.WARNING,
    Severity.CRITICAL: logging.ERROR,
}


class Notifier(ABC):
    @abstractmethod
    def notify(self, alert: Alert) -> None: ...


class LogNotifier(Notifier):
    def notify(self, alert: Alert) -> None:
        log.log(_LEVELS[alert.severity], "[%s] %s", alert.rule, alert.message)


class WebhookNotifier(Notifier):
    """POSTs the alert as JSON. Failures are logged, never raised."""

    def __init__(self, url: str, timeout: float = 5.0, headers: dict[str, str] | None = None):
        self.url = url
        self.timeout = timeout
        self.headers = {"Content-Type": "application/json", **(headers or {})}

    @staticmethod
    def payload(alert: Alert) -> bytes:
        body = asdict(alert)
        body["severity"] = str(alert.severity)
        body["timestamp"] = alert.timestamp.isoformat()
        return json.dumps(body).encode("utf-8")

    def notify(self, alert: Alert) -> None:
        req = urllib.request.Request(self.url, data=self.payload(alert), method="POST")
        for k, v in self.headers.items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout):
                pass
        except (urllib.error.URLError, TimeoutError) as exc:
            log.warning("webhook %s failed: %s", self.url, exc)


def build_notifier(spec: dict) -> Notifier:
    spec = dict(spec)
    kind = spec.pop("type", None)
    if kind == "log":
        return LogNotifier()
    if kind == "webhook":
        return WebhookNotifier(**spec)
    raise ValueError(f"unknown notifier type {kind!r}")
