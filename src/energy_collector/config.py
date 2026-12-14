"""Configuration loading: YAML file overlaid with environment variables.

Precedence (highest first): environment variables, YAML file, defaults.

Environment variables use the ``EC_`` prefix and ``__`` as a section
separator, e.g. ``EC_MQTT__HOST=broker`` or ``EC_STORAGE__SQLITE_PATH=/data/e.db``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any, get_type_hints

import yaml

ENV_PREFIX = "EC_"


@dataclass
class Subscription:
    topic: str
    format: str = "auto"
    qos: int = 1
    site_level: int | None = None  # topic segment holding the site id
    device_level: int | None = None  # topic segment holding the device id


@dataclass
class MqttConfig:
    host: str = "localhost"
    port: int = 1883
    client_id: str = "energy-collector"
    username: str | None = None
    password: str | None = None
    keepalive: int = 60
    tls: bool = False
    subscriptions: list[Subscription] = field(
        default_factory=lambda: [
            Subscription("site/+/inverter/+/telemetry", site_level=1, device_level=3),
            Subscription("site/+/datalogger/+/telemetry", site_level=1, device_level=3),
        ]
    )


@dataclass
class StorageConfig:
    sqlite_path: str = "data/energy.db"
    line_protocol_path: str | None = None
    influx_url: str | None = None
    influx_org: str = "energy"
    influx_bucket: str = "telemetry"
    influx_token: str | None = None


@dataclass
class AlertsConfig:
    tick_interval_s: float = 30.0
    rules: list[dict[str, Any]] = field(default_factory=list)
    notifiers: list[dict[str, Any]] = field(default_factory=lambda: [{"type": "log"}])


@dataclass
class Settings:
    mqtt: MqttConfig = field(default_factory=MqttConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)
    alerts: AlertsConfig = field(default_factory=AlertsConfig)
    log_level: str = "INFO"


class ConfigError(ValueError):
    pass


def _coerce(value: str, target: Any) -> Any:
    origin = getattr(target, "__args__", None)
    if origin and type(None) in origin:  # Optional[X]
        if value.lower() in {"", "none", "null"}:
            return None
        target = next(t for t in origin if t is not type(None))
    if target is bool:
        return value.strip().lower() in {"1", "true", "yes", "on"}
    if target in (int, float, str):
        return target(value)
    return yaml.safe_load(value)  # lists/dicts as inline YAML


def _build(cls: type, data: dict[str, Any]) -> Any:
    hints = get_type_hints(cls)
    kwargs: dict[str, Any] = {}
    known = {f.name for f in fields(cls)}
    unknown = set(data) - known
    if unknown:
        raise ConfigError(f"unknown keys for {cls.__name__}: {sorted(unknown)}")
    for name, value in data.items():
        hint = hints[name]
        if is_dataclass(hint) and isinstance(value, dict):
            value = _build(hint, value)
        elif name == "subscriptions":
            value = [Subscription(**s) if isinstance(s, dict) else s for s in value]
        kwargs[name] = value
    return cls(**kwargs)


def _apply_env(obj: Any, env: dict[str, str], prefix: str) -> None:
    hints = get_type_hints(type(obj))
    for f in fields(obj):
        key = f"{prefix}{f.name.upper()}"
        current = getattr(obj, f.name)
        if is_dataclass(current):
            _apply_env(current, env, key + "__")
        elif key in env:
            setattr(obj, f.name, _coerce(env[key], hints[f.name]))


def load_settings(path: str | Path | None = None, env: dict[str, str] | None = None) -> Settings:
    env = dict(os.environ if env is None else env)
    path = path or env.get(f"{ENV_PREFIX}CONFIG")
    data: dict[str, Any] = {}
    if path:
        p = Path(path)
        if not p.is_file():
            raise ConfigError(f"config file not found: {p}")
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise ConfigError("config root must be a mapping")
    settings = _build(Settings, data)
    _apply_env(settings, env, ENV_PREFIX)
    return settings
