"""Send outbox events to webhooks. Run by the control plane worker.

At least once: a receiver that gets an event twice must ignore the second, by its ID.
"""

import asyncio
import hashlib
import hmac
import json
import ssl
import time
import uuid
from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache
from typing import Any

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.actions import Action
from app.modules.audit import ActionEvent
from app.modules.notifications.models import DeliveryStatus, OutboxEvent, Webhook

BATCH = 20
MAX_TRIES = 10
TIMEOUT_SECONDS = 10.0
# Longer than any try takes, so that a live try is never repeated.
_TAKEOVER_AFTER = timedelta(seconds=60)


@dataclass(frozen=True, slots=True)
class _Delivery:
    id: uuid.UUID
    tries: int
    url: str
    secret: str
    body: bytes


@lru_cache
def _tls() -> ssl.SSLContext:
    """Loading the certificate authorities blocks for longer than sending a batch."""
    return httpx.create_ssl_context()


def sign(secret: str, body: bytes, timestamp: int) -> str:
    """The Atlas-Signature header. The time is signed too, so that old copies expire."""
    digest = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256)
    return f"t={timestamp},v1={digest.hexdigest()}"


async def deliver_events(
    sessions: async_sessionmaker[AsyncSession], transport: httpx.AsyncBaseTransport | None = None
) -> int:
    """Try one batch and return its size. Several workers can run this together."""
    async with sessions() as session, session.begin():
        batch = await _take(session)
    if not batch:
        return 0
    # Redirects are not followed: the configured URL is the only trusted one.
    async with httpx.AsyncClient(
        timeout=TIMEOUT_SECONDS, transport=transport, verify=_tls()
    ) as http:
        errors = await asyncio.gather(*(_send(http, item) for item in batch))
    async with sessions() as session, session.begin():
        for item, error in zip(batch, errors, strict=True):
            await _finish(session, item, error)
    return len(batch)


async def _take(session: AsyncSession) -> list[_Delivery]:
    now = func.clock_timestamp()
    due = (
        select(OutboxEvent.id)
        .join(Webhook, Webhook.id == OutboxEvent.webhook_id)
        .where(
            OutboxEvent.status == DeliveryStatus.PENDING,
            OutboxEvent.next_try_at <= now,
            Webhook.disabled_at.is_(None),
        )
        .order_by(OutboxEvent.next_try_at)
        .limit(BATCH)
        .with_for_update(skip_locked=True, of=OutboxEvent)
    )
    ids = (await session.scalars(due)).all()
    if not ids:
        return []
    await session.execute(
        update(OutboxEvent)
        .where(OutboxEvent.id.in_(ids))
        .values(tries=OutboxEvent.tries + 1, next_try_at=now + _TAKEOVER_AFTER)
        .execution_options(synchronize_session=False)
    )
    rows = await session.execute(
        select(OutboxEvent, Webhook, ActionEvent, Action)
        .join(Webhook, Webhook.id == OutboxEvent.webhook_id)
        .join(ActionEvent, ActionEvent.id == OutboxEvent.action_event_id)
        .join(Action, Action.id == ActionEvent.action_id)
        .where(OutboxEvent.id.in_(ids))
    )
    return [
        _Delivery(outbox.id, outbox.tries, webhook.url, webhook.signing_secret, _body(event, action))
        for outbox, webhook, event, action in rows
    ]


def _body(event: ActionEvent, action: Action) -> bytes:
    """No input, reasons, or evidence: receivers read those through the API."""
    content: dict[str, Any] = {
        "id": str(event.id),
        "type": event.event_type,
        "created_at": event.created_at.isoformat(),
        "project_id": str(event.project_id),
        # Events can arrive out of order. This is their order within the action.
        "sequence": event.sequence,
        "from_state": event.from_state,
        "to_state": event.to_state,
        "action": {"id": str(action.id), "name": action.name, "operation_key": action.operation_key},
    }
    return json.dumps(content).encode()


async def _send(http: httpx.AsyncClient, item: _Delivery) -> str | None:
    """Return why it failed, or None."""
    headers = {
        "Content-Type": "application/json",
        "Atlas-Signature": sign(item.secret, item.body, int(time.time())),
    }
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            async with http.stream("POST", item.url, content=item.body, headers=headers) as reply:
                return None if reply.is_success else f"HTTP {reply.status_code}"
    except (httpx.HTTPError, httpx.InvalidURL, TimeoutError) as exc:
        return type(exc).__name__  # messages can contain credentials from the URL


async def _finish(session: AsyncSession, item: _Delivery, error: str | None) -> None:
    now = func.clock_timestamp()
    if error is None:
        values: dict[str, Any] = {
            "status": DeliveryStatus.DELIVERED, "delivered_at": now, "last_error": None
        }
    elif item.tries >= MAX_TRIES:
        values = {"status": DeliveryStatus.FAILED, "last_error": error}
    else:
        wait = min(timedelta(seconds=5) * 3 ** (item.tries - 1), timedelta(hours=1))
        values = {"next_try_at": now + wait, "last_error": error}
    await session.execute(
        update(OutboxEvent)
        .where(
            OutboxEvent.id == item.id,
            OutboxEvent.status == DeliveryStatus.PENDING,
            OutboxEvent.tries == item.tries,  # nobody took over
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
