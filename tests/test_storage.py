from datetime import UTC, datetime, timedelta

import pytest

from energy_collector.models import Measurement
from energy_collector.storage import (
    CompositeRepository,
    LineProtocolFileRepository,
    SQLiteRepository,
    to_line,
)

T0 = datetime(2025, 6, 1, 12, tzinfo=UTC)


def m(metric="ac_power", value=1000.0, offset=0, device="INV-1"):
    return Measurement(device, metric, value, "W", T0 + timedelta(minutes=offset), "s1")


@pytest.fixture
def repo():
    r = SQLiteRepository(":memory:")
    yield r
    r.close()


def test_sqlite_roundtrip(repo):
    assert repo.save_many([m(offset=0), m(offset=1, value=1200.0)]) == 2
    rows = repo.query("INV-1", "ac_power")
    assert [r.value for r in rows] == [1000.0, 1200.0]
    assert rows[0] == m(offset=0)


def test_sqlite_ignores_duplicates(repo):
    repo.save_many([m()])
    assert repo.save_many([m()]) == 0
    assert len(repo.query("INV-1")) == 1


def test_sqlite_filters(repo):
    repo.save_many([m(offset=i) for i in range(5)] + [m("temperature", 40.0)] + [m(device="X")])
    assert len(repo.query("INV-1", "ac_power", since=T0 + timedelta(minutes=3))) == 2
    assert len(repo.query("INV-1", limit=2)) == 2
    assert len(repo.query("INV-1")) == 6


def test_sqlite_on_disk(tmp_path):
    path = tmp_path / "sub" / "e.db"
    r = SQLiteRepository(path)
    r.save_many([m()])
    r.close()
    assert len(SQLiteRepository(path).query("INV-1")) == 1


def test_line_protocol_format():
    line = to_line(Measurement("INV 1", "ac_power", 4200, "W", T0, "site,a"))
    assert line == (
        r"energy,site=site\,a,device=INV\ 1,metric=ac_power,unit=W value=4200.0 "
        "1748779200000000000"
    )


def test_line_protocol_file(tmp_path):
    path = tmp_path / "out.lp"
    sink = LineProtocolFileRepository(path)
    assert sink.save_many([m(), m(offset=1)]) == 2
    assert len(path.read_text().splitlines()) == 2
    with pytest.raises(NotImplementedError):
        sink.query("INV-1")


def test_composite_writes_everywhere_and_reads_first_readable(tmp_path, repo):
    sink = LineProtocolFileRepository(tmp_path / "out.lp")
    comp = CompositeRepository([sink, repo])
    comp.save_many([m()])
    assert (tmp_path / "out.lp").exists()
    assert len(comp.query("INV-1")) == 1
