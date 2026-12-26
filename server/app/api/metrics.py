"""GET /metrics for Prometheus. Counts for the whole installation, without names.

Not for the public: the production proxy does not forward it.
"""

from fastapi import APIRouter, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from prometheus_client.core import CollectorRegistry, GaugeMetricFamily
from sqlalchemy import text

from app.shared.database.session import get_async_engine

router = APIRouter()

# name -> (help, query for its value). Every query reads a small index.
_VALUES = {
    "atlas_lease_overdue_seconds": (
        "How long the oldest expired attempt lease has waited for the worker",
        """SELECT max(clock_timestamp() - lease_expires_at) FROM action_attempts
        WHERE status = 'ACTIVE' AND lease_expires_at < clock_timestamp()""",
    ),
    "atlas_lookup_overdue_seconds": (
        "How long the oldest due lookup has waited for an application",
        """SELECT max(clock_timestamp() - next_lookup_at) FROM reconciliation_requests
        WHERE status = 'PENDING' AND next_lookup_at < clock_timestamp()""",
    ),
    "atlas_delivery_overdue_seconds": (
        "How long the oldest due webhook message has waited for the worker",
        """SELECT max(clock_timestamp() - o.next_try_at) FROM outbox_events o
        JOIN webhooks w ON w.id = o.webhook_id AND w.disabled_at IS NULL
        WHERE o.status = 'PENDING' AND o.next_try_at < clock_timestamp()""",
    ),
    "atlas_failed_deliveries": (
        "Webhook messages that Atlas stopped trying to send",
        "SELECT count(*) FROM outbox_events WHERE status = 'FAILED'",
    ),
}
_OPEN = """
    SELECT state, count(*), extract(epoch FROM clock_timestamp() - min(updated_at))
    FROM actions
    WHERE state IN
        ('AWAITING_APPROVAL', 'EXECUTING', 'OUTCOME_UNKNOWN', 'RECONCILING', 'MANUAL_REVIEW')
    GROUP BY state"""


async def _read() -> list[GaugeMetricFamily]:
    count = GaugeMetricFamily("atlas_open_actions", "Unfinished actions", labels=["state"])
    oldest = GaugeMetricFamily(
        "atlas_open_action_oldest_seconds",
        "Time since the longest unchanged action in this state changed",
        labels=["state"],
    )
    gauges = [count, oldest]
    async with get_async_engine().connect() as connection:
        for state, number, age in await connection.execute(text(_OPEN)):
            count.add_metric([state], number)
            oldest.add_metric([state], float(age))
        for name, (description, query) in _VALUES.items():
            value = await connection.scalar(text(query))
            seconds = value.total_seconds() if hasattr(value, "total_seconds") else value
            gauges.append(GaugeMetricFamily(name, description, value=seconds or 0))
    return gauges


class _Collected:
    def __init__(self, gauges: list[GaugeMetricFamily]) -> None:
        self._gauges = gauges

    def collect(self) -> list[GaugeMetricFamily]:
        return self._gauges


@router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    registry = CollectorRegistry()
    registry.register(_Collected(await _read()))
    body = generate_latest() + generate_latest(registry)
    return Response(body, media_type=CONTENT_TYPE_LATEST)
