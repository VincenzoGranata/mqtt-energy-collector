"""Device simulator: publishes realistic fake telemetry to an MQTT broker.

Inverter power follows a clear-sky bell curve between sunrise and sunset,
modulated by slow-moving cloud noise. Each simulated inverter speaks a
different payload dialect so the collector exercises every parser.

Usage::

    python -m energy_collector.simulator --host localhost --inverters 3 --interval 5
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import random
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

log = logging.getLogger("energy_simulator")

FORMATS = ("nested_json", "flat_kv")


def solar_fraction(ts: datetime, sunrise: float = 6.0, sunset: float = 20.0) -> float:
    """Clear-sky output as a fraction of peak (0..1) for the local hour of ``ts``."""
    hour = ts.hour + ts.minute / 60 + ts.second / 3600
    if not sunrise < hour < sunset:
        return 0.0
    x = (hour - sunrise) / (sunset - sunrise)
    return math.sin(math.pi * x) ** 1.5


@dataclass
class SimulatedInverter:
    device_id: str
    site_id: str
    peak_w: float
    fmt: str
    rng: random.Random = field(default_factory=random.Random)
    energy_today_wh: float = 0.0
    cloud: float = 1.0
    _day: int = -1

    def step(self, now: datetime, interval_s: float, time_scale: float = 1.0) -> dict:
        if now.toordinal() != self._day:
            self._day, self.energy_today_wh = now.toordinal(), 0.0
        # Cloud factor drifts slowly with occasional dips.
        self.cloud = min(1.0, max(0.2, self.cloud + self.rng.gauss(0, 0.05)))
        if self.rng.random() < 0.02:
            self.cloud *= 0.5
        power = self.peak_w * solar_fraction(now) * self.cloud
        self.energy_today_wh += power * interval_s * time_scale / 3600
        irr = 1000 * solar_fraction(now) * self.cloud
        return {
            "ac_power_w": round(power, 1),
            "dc_voltage_v": round(580 + 60 * solar_fraction(now) + self.rng.gauss(0, 3), 1)
            if power > 0
            else 0.0,
            "energy_today_wh": round(self.energy_today_wh, 1),
            "temperature_c": round(25 + 0.025 * irr + self.rng.gauss(0, 0.5), 1),
        }

    def payload(self, reading: dict, now: datetime) -> bytes:
        if self.fmt == "nested_json":
            doc = {
                "device": {"serial": self.device_id},
                "ts": now.isoformat().replace("+00:00", "Z"),
                "data": {
                    "ac": {
                        "power": {"value": round(reading["ac_power_w"] / 1000, 3), "unit": "kW"}
                    },
                    "dc": {"voltage": {"value": reading["dc_voltage_v"], "unit": "V"}},
                    "energy": {
                        "today": {
                            "value": round(reading["energy_today_wh"] / 1000, 3),
                            "unit": "kWh",
                        }
                    },
                    "temperature": {"value": reading["temperature_c"], "unit": "C"},
                },
            }
        else:
            doc = {
                "id": self.device_id,
                "time": int(now.timestamp()),
                "pac": f"{reading['ac_power_w']}W",
                "vdc": f"{reading['dc_voltage_v']}V",
                "e_day": f"{reading['energy_today_wh'] / 1000:.3f}kWh",
                "t_int": f"{reading['temperature_c']}°C",
            }
        return json.dumps(doc, ensure_ascii=False).encode("utf-8")

    @property
    def topic(self) -> str:
        return f"site/{self.site_id}/inverter/{self.device_id}/telemetry"


def datalogger_payload(device_id: str, now: datetime, rng: random.Random) -> bytes:
    irr = 1000 * solar_fraction(now) * rng.uniform(0.85, 1.0)
    t_amb = 18 + 8 * solar_fraction(now) + rng.gauss(0, 0.3)
    t_mod = t_amb + 0.03 * irr
    stamp = now.isoformat().replace("+00:00", "Z")
    return f"{device_id};{stamp};irr={irr:.0f}W/m2;t_amb={t_amb:.1f}C;t_mod={t_mod:.1f}C".encode()


def main(argv: list[str] | None = None) -> None:
    env = os.environ.get
    p = argparse.ArgumentParser(prog="energy-simulator", description="Publish fake telemetry.")
    p.add_argument("--host", default=env("SIM_MQTT_HOST", "localhost"))
    p.add_argument("--port", type=int, default=int(env("SIM_MQTT_PORT", "1883")))
    p.add_argument("--site", default=env("SIM_SITE", "demo-site"))
    p.add_argument("--inverters", type=int, default=int(env("SIM_INVERTERS", "3")))
    p.add_argument("--peak-kw", type=float, default=float(env("SIM_PEAK_KW", "6")))
    p.add_argument("--interval", type=float, default=float(env("SIM_INTERVAL", "5")))
    p.add_argument("--seed", type=int, default=None)
    args = p.parse_args(argv)

    import paho.mqtt.client as mqtt  # imported lazily so the module is importable in tests

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    rng = random.Random(args.seed)
    inverters = [
        SimulatedInverter(
            f"INV-{i + 1:03d}",
            args.site,
            args.peak_kw * 1000 * rng.uniform(0.9, 1.1),
            FORMATS[i % len(FORMATS)],
            random.Random(rng.random()),
        )
        for i in range(args.inverters)
    ]
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="energy-simulator")
    client.connect_async(args.host, args.port)
    client.loop_start()
    log.info(
        "publishing %d inverters + 1 datalogger to %s:%d every %.0fs",
        len(inverters),
        args.host,
        args.port,
        args.interval,
    )
    try:
        while True:
            now = datetime.now(UTC)
            for inv in inverters:
                client.publish(inv.topic, inv.payload(inv.step(now, args.interval), now), qos=1)
            client.publish(
                f"site/{args.site}/datalogger/ENV-001/telemetry",
                datalogger_payload("ENV-001", now, rng),
                qos=1,
            )
            time.sleep(args.interval)
    except KeyboardInterrupt:
        pass
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
