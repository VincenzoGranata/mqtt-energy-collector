"""Repository interface for persisting measurements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from datetime import datetime

from energy_collector.models import Measurement


class MeasurementRepository(ABC):
    """Persistence port. Implementations must be safe to call from one thread."""

    @abstractmethod
    def save_many(self, measurements: Iterable[Measurement]) -> int:
        """Persist measurements and return how many were written."""

    def query(
        self,
        device_id: str,
        metric: str | None = None,
        since: datetime | None = None,
        limit: int = 1000,
    ) -> Sequence[Measurement]:
        """Return measurements ordered by time. Write-only sinks may not support it."""
        raise NotImplementedError(f"{type(self).__name__} is write-only")

    def close(self) -> None:  # noqa: B027 - optional hook
        """Release resources."""


class CompositeRepository(MeasurementRepository):
    """Fan-out writer: every measurement goes to all configured sinks.

    Reads are served by the first repository that supports them.
    """

    def __init__(self, repositories: Sequence[MeasurementRepository]) -> None:
        if not repositories:
            raise ValueError("at least one repository is required")
        self._repos = list(repositories)

    def save_many(self, measurements: Iterable[Measurement]) -> int:
        batch = list(measurements)
        return max(repo.save_many(batch) for repo in self._repos)

    def query(self, device_id, metric=None, since=None, limit=1000):
        for repo in self._repos:
            try:
                return repo.query(device_id, metric, since, limit)
            except NotImplementedError:
                continue
        raise NotImplementedError("no readable repository configured")

    def close(self) -> None:
        for repo in self._repos:
            repo.close()
