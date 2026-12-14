import pytest

from energy_collector.alerts import AlertEngine, ThresholdRule
from energy_collector.config import Subscription
from energy_collector.pipeline import Pipeline, topic_matches
from energy_collector.storage import SQLiteRepository


@pytest.mark.parametrize(
    ("pattern", "topic", "expected"),
    [
        ("site/+/inverter/+/telemetry", "site/a/inverter/i1/telemetry", True),
        ("site/+/inverter/+/telemetry", "site/a/inverter/i1", False),
        ("site/#", "site/a/b/c", True),
        ("site/+", "other/a", False),
    ],
)
def test_topic_matches(pattern, topic, expected):
    assert topic_matches(pattern, topic) is expected


@pytest.fixture
def pipeline():
    repo = SQLiteRepository(":memory:")
    engine = AlertEngine([ThresholdRule("hot", metric="temperature", max=60)])
    subs = [Subscription("site/+/inverter/+/telemetry", site_level=1, device_level=3)]
    return Pipeline(subs, repo, engine)


def test_pipeline_end_to_end(pipeline):
    payload = b'{"time": 1748779200, "pac": "2kW", "t_int": "65C"}'
    ms = pipeline.handle("site/naples-01/inverter/INV-7/telemetry", payload)
    assert {m.device_id for m in ms} == {"INV-7"}
    assert {m.site_id for m in ms} == {"naples-01"}
    assert pipeline.stats.stored == 2
    assert pipeline.stats.alerts == 1
    assert len(pipeline.repository.query("INV-7")) == 2


def test_pipeline_rejects_bad_payload(pipeline):
    assert pipeline.handle("site/a/inverter/b/telemetry", b"garbage") == []
    assert pipeline.stats.rejected == 1


def test_pipeline_ignores_unmatched_topic(pipeline):
    assert pipeline.handle("foo/bar", b"{}") == []
    assert pipeline.stats.rejected == 0
