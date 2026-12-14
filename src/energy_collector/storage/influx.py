"""InfluxDB line protocol sinks.

Two transports are provided:

* :class:`LineProtocolFileRepository` appends to a local ``.lp`` file that can
  be bulk-imported later (``influx write -f``) or tailed by Telegraf.
* :class:`InfluxHttpRepository` posts to the InfluxDB v2 ``/api/v2/write``
  endpoint using only the standard library.
"""

from __future__ import annotations

import logging
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable
from pathlib import Path

from energy_collector.models import Measurement
from energy_collector.storage.base import MeasurementRepository

log = logging.getLogger(__name__)


def _escape_tag(value: str) -> str:
    return value.replace("\\", "\\\\").replace(",", r"\,").replace("=", r"\=").replace(" ", r"\ ")


def to_line(m: Measurement, measurement: str = "energy") -> str:
    """Serialize a measurement to a single line-protocol record (ns precision)."""
    tags = [f"device={_escape_tag(m.device_id)}", f"metric={_escape_tag(m.metric)}"]
    if m.site_id:
        tags.insert(0, f"site={_escape_tag(m.site_id)}")
    tags.append(f"unit={_escape_tag(m.unit)}")
    ts_ns = int(m.timestamp.timestamp() * 1_000_000_000)
    return f"{measurement},{','.join(tags)} value={float(m.value)!r} {ts_ns}"


class LineProtocolFileRepository(MeasurementRepository):
    def __init__(self, path: str | Path = "data/energy.lp", measurement: str = "energy") -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.measurement = measurement
        self._lock = threading.Lock()

    def save_many(self, measurements: Iterable[Measurement]) -> int:
        lines = [to_line(m, self.measurement) for m in measurements]
        if not lines:
            return 0
        with self._lock, self.path.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        return len(lines)


class InfluxHttpRepository(MeasurementRepository):
    def __init__(
        self,
        url: str,
        org: str,
        bucket: str,
        token: str = "",
        measurement: str = "energy",
        timeout: float = 5.0,
    ) -> None:
        query = urllib.parse.urlencode({"org": org, "bucket": bucket, "precision": "ns"})
        self.endpoint = f"{url.rstrip('/')}/api/v2/write?{query}"
        self.token = token
        self.measurement = measurement
        self.timeout = timeout

    def save_many(self, measurements: Iterable[Measurement]) -> int:
        lines = [to_line(m, self.measurement) for m in measurements]
        if not lines:
            return 0
        req = urllib.request.Request(
            self.endpoint, data="\n".join(lines).encode("utf-8"), method="POST"
        )
        req.add_header("Content-Type", "text/plain; charset=utf-8")
        if self.token:
            req.add_header("Authorization", f"Token {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout):
                pass
        except urllib.error.URLError as exc:
            log.error("influx write failed: %s", exc)
            return 0
        return len(lines)
