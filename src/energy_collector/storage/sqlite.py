"""SQLite repository (default storage, zero external dependencies)."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

from energy_collector.models import Measurement
from energy_collector.storage.base import MeasurementRepository

SCHEMA = """
CREATE TABLE IF NOT EXISTS measurements (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id   TEXT,
    device_id TEXT    NOT NULL,
    metric    TEXT    NOT NULL,
    value     REAL    NOT NULL,
    unit      TEXT    NOT NULL,
    ts        INTEGER NOT NULL,           -- epoch milliseconds, UTC
    UNIQUE (device_id, metric, ts)
);
CREATE INDEX IF NOT EXISTS ix_measurements_device_metric_ts
    ON measurements (device_id, metric, ts);
"""


def _to_ms(ts: datetime) -> int:
    return int(ts.timestamp() * 1000)


def _from_ms(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000.0, tz=UTC)


class SQLiteRepository(MeasurementRepository):
    """Stores measurements in a single table; duplicates are ignored."""

    def __init__(self, path: str | Path = "data/energy.db") -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)

    def save_many(self, measurements: Iterable[Measurement]) -> int:
        rows = [
            (m.site_id, m.device_id, m.metric, m.value, m.unit, _to_ms(m.timestamp))
            for m in measurements
        ]
        if not rows:
            return 0
        with self._lock, self._conn:
            before = self._conn.total_changes
            self._conn.executemany(
                "INSERT OR IGNORE INTO measurements "
                "(site_id, device_id, metric, value, unit, ts) VALUES (?, ?, ?, ?, ?, ?)",
                rows,
            )
            return self._conn.total_changes - before

    def query(self, device_id, metric=None, since=None, limit=1000):
        sql = "SELECT site_id, device_id, metric, value, unit, ts FROM measurements "
        sql += "WHERE device_id = ?"
        params: list[object] = [device_id]
        if metric:
            sql += " AND metric = ?"
            params.append(metric)
        if since:
            sql += " AND ts >= ?"
            params.append(_to_ms(since))
        sql += " ORDER BY ts ASC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [
            Measurement(device, met, val, unit, _from_ms(ts), site)
            for site, device, met, val, unit, ts in rows
        ]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
