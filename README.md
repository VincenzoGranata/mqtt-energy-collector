# mqtt-energy-collector

[![CI](https://github.com/VincenzoGranata/mqtt-energy-collector/actions/workflows/ci.yml/badge.svg)](https://github.com/VincenzoGranata/mqtt-energy-collector/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

A small, dependency-light Python microservice that ingests telemetry from
**solar inverters** and **environmental dataloggers** over MQTT, normalizes
heterogeneous payloads into one canonical model, stores the data and raises
alerts when something goes wrong in the field.

Field fleets are rarely homogeneous: one inverter family sends nested JSON in
kW, another sends flat strings like `"3950W"`, a weather station pushes
semicolon separated lines. This service hides those differences behind a
single `Measurement` type so storage, dashboards and alerting only ever see
watts, watt-hours and degrees Celsius.

## Features

- **MQTT ingestion** with `paho-mqtt` 2.x, wildcard subscriptions, automatic reconnect, optional TLS and auth.
- **Pluggable payload parsers** (Strategy pattern) with automatic format detection - three formats included.
- **Unit normalization** to canonical units: `kW/MW/mW -> W`, `kWh/MWh -> Wh`, `°F/K -> degC`, `kV/mV -> V`.
- **Repository-based storage**: SQLite by default, plus optional InfluxDB line-protocol file and HTTP sinks, fanned out by a composite repository.
- **Rule-based alerting**: thresholds, rate-of-change and heartbeat/offline detection, edge-triggered with automatic resolution messages.
- **Observer-based notifiers**: log and webhook out of the box; adding Slack, e-mail or MQTT republishing is a single class.
- **Config via YAML + environment variables**, 12-factor friendly.
- **Device simulator** generating a realistic daily solar curve with cloud noise.
- **Docker Compose** stack (Mosquitto + collector + simulator) for a one-command demo.

## Architecture

```mermaid
flowchart LR
    subgraph Field
        INV1[Inverter<br/>nested JSON]
        INV2[Inverter<br/>flat key/value]
        ENV[Datalogger<br/>CSV line]
    end

    INV1 & INV2 & ENV -->|MQTT publish| BROKER[(Mosquitto)]
    BROKER -->|subscribe<br/>site/+/inverter/+/telemetry| SVC

    subgraph SVC[energy-collector]
        direction LR
        CLIENT[MQTT client] --> PIPE[Pipeline]
        PIPE --> REG{Parser registry}
        REG --> P1[NestedJsonParser]
        REG --> P2[FlatKeyValueParser]
        REG --> P3[CsvLineParser]
        P1 & P2 & P3 --> UNITS[Unit normalization]
        UNITS --> M[[Measurement]]
        M --> REPO[Repository]
        M --> ENGINE[Alert engine]
        ENGINE --> N1[LogNotifier]
        ENGINE --> N2[WebhookNotifier]
    end

    REPO --> SQLITE[(SQLite)]
    REPO --> LP[(Line protocol file)]
    REPO --> INFLUX[(InfluxDB)]
    N2 --> HOOK[HTTP endpoint]
```

### Data flow

1. The MQTT client receives a message and hands `(topic, payload)` to the `Pipeline`.
2. The pipeline finds the matching subscription and extracts `site_id` / `device_id` from the configured topic levels.
3. The `ParserRegistry` uses the configured format, or sniffs the payload when `format: auto`.
4. The parser decodes the payload, converts every value to its canonical unit and returns a list of `Measurement` objects.
5. Measurements are written through the `MeasurementRepository` (duplicates on `(device, metric, ts)` are ignored).
6. The `AlertEngine` evaluates every rule and notifies subscribed notifiers. A periodic `tick()` catches devices that went silent.

Malformed payloads are logged and counted as `rejected`; they never crash the service.

### Canonical model

```python
@dataclass(frozen=True)
class Measurement:
    device_id: str
    metric: str        # e.g. ac_power, energy_today, temperature
    value: float       # always in canonical unit
    unit: str          # W, Wh, degC, V, A, %, W/m2, Hz, var
    timestamp: datetime  # timezone-aware, UTC
    site_id: str | None
```

## Supported payload formats

### `nested_json` (vendor A)

Values are objects with explicit `value` and `unit`; nested keys are flattened with `_`.

```json
{
  "device": {"serial": "INV-001"},
  "ts": "2025-06-01T12:00:00Z",
  "data": {
    "ac": {"power": {"value": 4.2, "unit": "kW"}},
    "energy": {"today": {"value": 18.4, "unit": "kWh"}},
    "temperature": {"value": 41.5, "unit": "C"}
  }
}
```

→ `ac_power=4200 W`, `energy_today=18400 Wh`, `temperature=41.5 degC`

### `flat_kv` (vendor B)

Flat object, unit embedded as a suffix. Short vendor field names are mapped to canonical metrics.

```json
{"id": "INV-002", "time": 1748779200, "pac": "3950W", "e_day": "12.7kWh", "t_int": "38.2°C", "vdc": "612V"}
```

→ `ac_power=3950 W`, `energy_today=12700 Wh`, `temperature=38.2 degC`, `dc_voltage=612 V`

### `csv_line` (datalogger)

`<device>;<timestamp>;<metric>=<value><unit>;...` - commas are accepted as separators too.

```text
ENV-01;2025-06-01T12:00:00Z;irr=845W/m2;t_amb=27.4C;t_mod=48.1C
```

→ `irradiance=845 W/m2`, `ambient_temperature=27.4 degC`, `module_temperature=48.1 degC`

Timestamps may be ISO-8601, epoch seconds or epoch milliseconds. If a payload
has no device id, the one extracted from the topic is used.

### Adding a format

```python
from energy_collector.parsers import ParserRegistry, PayloadParser

class MyParser(PayloadParser):
    name = "my_format"
    def can_parse(self, payload: bytes) -> bool: ...
    def parse(self, payload, ctx) -> list[Measurement]: ...

registry = ParserRegistry()
registry.register(MyParser())
```

## Configuration

Settings are loaded from a YAML file (`--config` or `EC_CONFIG`) and then
overridden by environment variables named `EC_<SECTION>__<KEY>`.
See [`config/collector.example.yaml`](config/collector.example.yaml).

| Key | Env var | Default | Description |
|---|---|---|---|
| `log_level` | `EC_LOG_LEVEL` | `INFO` | Python log level |
| `mqtt.host` | `EC_MQTT__HOST` | `localhost` | Broker hostname |
| `mqtt.port` | `EC_MQTT__PORT` | `1883` | Broker port |
| `mqtt.client_id` | `EC_MQTT__CLIENT_ID` | `energy-collector` | MQTT client id |
| `mqtt.username` / `password` | `EC_MQTT__USERNAME` / `EC_MQTT__PASSWORD` | – | Broker credentials |
| `mqtt.tls` | `EC_MQTT__TLS` | `false` | Enable TLS with system CAs |
| `mqtt.subscriptions[]` | – | inverter + datalogger topics | `topic`, `format`, `qos`, `site_level`, `device_level` |
| `storage.sqlite_path` | `EC_STORAGE__SQLITE_PATH` | `data/energy.db` | SQLite file (`:memory:` allowed) |
| `storage.line_protocol_path` | `EC_STORAGE__LINE_PROTOCOL_PATH` | – | Append line protocol to this file |
| `storage.influx_url` | `EC_STORAGE__INFLUX_URL` | – | InfluxDB v2 base URL |
| `storage.influx_org` / `influx_bucket` | `EC_STORAGE__INFLUX_ORG` / `..._BUCKET` | `energy` / `telemetry` | InfluxDB target |
| `storage.influx_token` | `EC_STORAGE__INFLUX_TOKEN` | – | InfluxDB API token |
| `alerts.tick_interval_s` | `EC_ALERTS__TICK_INTERVAL_S` | `30` | Heartbeat check / stats interval |
| `alerts.rules[]` | – | `[]` | Alert rule definitions |
| `alerts.notifiers[]` | – | `[{type: log}]` | Notifier definitions |

### Alert rules

| Type | Parameters | Fires when |
|---|---|---|
| `threshold` | `metric`, `min`, `max` | value leaves `[min, max]` |
| `rate_of_change` | `metric`, `max_per_minute` | `abs(dv/dt)` exceeds the limit |
| `heartbeat` | `timeout_s` | device silent for longer than `timeout_s` |

All rules accept `name`, `severity` (`info` / `warning` / `critical`) and a
`device` glob (e.g. `INV-*`). Alerts are edge-triggered: a condition alerts
once and a resolution is emitted when it clears.

## Quickstart

```bash
git clone https://github.com/VincenzoGranata/mqtt-energy-collector.git
cd mqtt-energy-collector
docker compose up --build
```

The simulator publishes three inverters (alternating payload dialects) and a
datalogger every five seconds. Watch the collector logs:

```bash
docker compose logs -f collector
```

Inspect stored data:

```bash
docker compose exec collector python -c "import sqlite3; \
  print(sqlite3.connect('/data/energy.db').execute( \
  'select device_id, metric, count(*) from measurements group by 1,2').fetchall())"
```

### Running locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
energy-collector --config config/collector.example.yaml
energy-simulator --host localhost --inverters 3 --interval 2   # in another shell
```

## Testing

The test suite runs without a broker; the MQTT layer is a thin shell around
the transport-agnostic `Pipeline`.

```bash
pytest            # unit tests: parsers, units, storage, alert rules, config, pipeline
ruff check .      # lint
ruff format --check .
```

## Project layout

```text
src/energy_collector/
├── models.py          # Measurement dataclass
├── units.py           # unit normalization
├── parsers/           # PayloadParser strategies + registry
├── storage/           # repository interface, SQLite, line protocol
├── alerts/            # rules, engine, notifiers
├── config.py          # YAML + env loader
├── pipeline.py        # parse -> store -> alert
├── service.py         # MQTT wiring
└── simulator.py       # fake device fleet
```

## Roadmap

- [ ] Batched / asynchronous writes with a bounded queue and back-pressure
- [ ] Prometheus `/metrics` endpoint for pipeline stats
- [ ] MQTT republish of normalized measurements (`normalized/<site>/<device>`)
- [ ] Alert de-duplication window and quiet hours
- [ ] Sparkplug B payload support
- [ ] Retention / downsampling job for SQLite
- [ ] Grafana dashboard provisioning in the compose stack

## License

[MIT](LICENSE) © 2025 Vincenzo Granata
