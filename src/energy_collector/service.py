"""Wiring: builds components from settings and runs the MQTT client loop."""

from __future__ import annotations

import logging
import signal
import threading

import paho.mqtt.client as mqtt

from energy_collector.alerts import AlertEngine, build_notifier, build_rule
from energy_collector.config import Settings
from energy_collector.pipeline import Pipeline
from energy_collector.storage import (
    CompositeRepository,
    InfluxHttpRepository,
    LineProtocolFileRepository,
    MeasurementRepository,
    SQLiteRepository,
)

log = logging.getLogger(__name__)


def build_repository(settings: Settings) -> MeasurementRepository:
    cfg = settings.storage
    repos: list[MeasurementRepository] = [SQLiteRepository(cfg.sqlite_path)]
    if cfg.line_protocol_path:
        repos.append(LineProtocolFileRepository(cfg.line_protocol_path))
    if cfg.influx_url:
        repos.append(
            InfluxHttpRepository(
                cfg.influx_url, cfg.influx_org, cfg.influx_bucket, cfg.influx_token or ""
            )
        )
    return repos[0] if len(repos) == 1 else CompositeRepository(repos)


def build_engine(settings: Settings) -> AlertEngine:
    engine = AlertEngine(build_rule(r) for r in settings.alerts.rules)
    for spec in settings.alerts.notifiers:
        engine.subscribe(build_notifier(spec))
    return engine


class CollectorService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.pipeline = Pipeline(
            settings.mqtt.subscriptions, build_repository(settings), build_engine(settings)
        )
        self._stop = threading.Event()
        cfg = settings.mqtt
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cfg.client_id)
        if cfg.username:
            self.client.username_pw_set(cfg.username, cfg.password)
        if cfg.tls:
            self.client.tls_set()
        self.client.reconnect_delay_set(min_delay=1, max_delay=60)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("connection refused: %s", reason_code)
            return
        log.info("connected to %s:%s", self.settings.mqtt.host, self.settings.mqtt.port)
        for sub in self.settings.mqtt.subscriptions:
            client.subscribe(sub.topic, qos=sub.qos)
            log.info("subscribed to %s (format=%s)", sub.topic, sub.format)

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        if not self._stop.is_set():
            log.warning("disconnected (%s), reconnecting", reason_code)

    def _on_message(self, client, userdata, msg: mqtt.MQTTMessage):
        try:
            self.pipeline.handle(msg.topic, msg.payload)
        except Exception:
            log.exception("unexpected error handling message on %s", msg.topic)

    def run(self) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: self._stop.set())
        cfg = self.settings.mqtt
        self.client.connect_async(cfg.host, cfg.port, keepalive=cfg.keepalive)
        self.client.loop_start()
        try:
            while not self._stop.wait(self.settings.alerts.tick_interval_s):
                self.pipeline.engine.tick()
                s = self.pipeline.stats
                log.info(
                    "stats received=%d stored=%d rejected=%d alerts=%d",
                    s.received,
                    s.stored,
                    s.rejected,
                    s.alerts,
                )
        finally:
            log.info("shutting down")
            self.client.disconnect()
            self.client.loop_stop()
            self.pipeline.repository.close()
