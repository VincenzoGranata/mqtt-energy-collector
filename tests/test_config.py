import pytest

from energy_collector.config import ConfigError, load_settings

YAML = """
mqtt:
  host: broker.local
  subscriptions:
    - topic: plant/+/inv/+
      format: flat_kv
      site_level: 1
      device_level: 3
storage:
  sqlite_path: /tmp/x.db
alerts:
  rules:
    - {type: threshold, name: hot, metric: temperature, max: 75}
"""


def test_defaults_without_file():
    s = load_settings(env={})
    assert s.mqtt.host == "localhost"
    assert s.mqtt.subscriptions[0].topic == "site/+/inverter/+/telemetry"


def test_yaml_and_env_override(tmp_path):
    cfg = tmp_path / "c.yaml"
    cfg.write_text(YAML)
    s = load_settings(
        cfg,
        env={
            "EC_MQTT__PORT": "8883",
            "EC_MQTT__TLS": "true",
            "EC_STORAGE__INFLUX_URL": "none",
            "EC_LOG_LEVEL": "DEBUG",
        },
    )
    assert s.mqtt.host == "broker.local"
    assert s.mqtt.port == 8883 and s.mqtt.tls is True
    assert s.mqtt.subscriptions[0].format == "flat_kv"
    assert s.storage.sqlite_path == "/tmp/x.db"
    assert s.storage.influx_url is None
    assert s.alerts.rules[0]["name"] == "hot"
    assert s.log_level == "DEBUG"


def test_config_path_from_env(tmp_path):
    cfg = tmp_path / "c.yaml"
    cfg.write_text("log_level: WARNING\n")
    assert load_settings(env={"EC_CONFIG": str(cfg)}).log_level == "WARNING"


def test_unknown_key_rejected(tmp_path):
    cfg = tmp_path / "c.yaml"
    cfg.write_text("mqtt:\n  hostname: x\n")
    with pytest.raises(ConfigError):
        load_settings(cfg, env={})


def test_missing_file():
    with pytest.raises(ConfigError):
        load_settings("does-not-exist.yaml", env={})
