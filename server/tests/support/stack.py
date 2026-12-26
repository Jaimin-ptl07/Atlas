"""Atlas as real processes on its own database, for tests that kill things."""

import contextlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Self

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

import app.model_registry  # noqa: F401 - register ORM models on Base.metadata
from app import admin
from app.shared.auth import Role
from app.shared.config import get_settings
from app.shared.database.base import Base
from tests.support.proxy import Cable

SERVER = Path(__file__).parents[2]
POLICY = json.loads((SERVER.parent / "examples/policies/refund.json").read_text("utf-8"))

# Each query finds what must never exist, whatever crashed.
INVARIANTS = {
    "the state is not the one in the latest event": """
        SELECT a.id FROM actions a WHERE a.state <> (
            SELECT e.to_state FROM action_events e
            WHERE e.action_id = a.id AND e.to_state IS NOT NULL
            ORDER BY e.sequence DESC LIMIT 1)""",
    "an event is missing": """
        SELECT action_id FROM action_events GROUP BY action_id
        HAVING count(*) <> max(sequence) OR min(sequence) <> 1""",
    "a transition does not start where the last one ended": """
        SELECT action_id FROM (
            SELECT action_id, from_state,
                   lag(to_state) OVER (PARTITION BY action_id ORDER BY sequence) AS previous
            FROM action_events WHERE to_state IS NOT NULL) steps
        WHERE previous IS NOT NULL AND from_state IS DISTINCT FROM previous""",
    "an event was not queued for the webhook": """
        SELECT e.id FROM action_events e JOIN webhooks w USING (tenant_id, project_id)
        LEFT JOIN outbox_events o ON o.action_event_id = e.id AND o.webhook_id = w.id
        WHERE o.id IS NULL""",
    "executing without exactly one active attempt": """
        SELECT a.id FROM actions a
        LEFT JOIN action_attempts t ON t.action_id = a.id AND t.status = 'ACTIVE'
        GROUP BY a.id HAVING (a.state = 'EXECUTING') <> (count(t.id) = 1)""",
    "an unknown outcome that nobody will look up": """
        SELECT a.id FROM actions a
        LEFT JOIN reconciliation_requests r
            ON r.action_id = a.id AND r.status IN ('PENDING', 'RUNNING')
        GROUP BY a.id
        HAVING (a.state IN ('OUTCOME_UNKNOWN', 'RECONCILING')) <> (count(r.id) = 1)""",
}


class Receiver(ThreadingHTTPServer):
    """A webhook endpoint that remembers what it got."""

    request_queue_size = 128

    daemon_threads = True

    def __init__(self) -> None:
        self.events: list[dict] = []
        self.hold: threading.Event | None = None
        super().__init__(("127.0.0.1", 0), _ReceiverHandler)
        threading.Thread(target=self.serve_forever, daemon=True).start()


class _ReceiverHandler(BaseHTTPRequestHandler):
    server: Receiver

    def do_POST(self) -> None:
        self.server.events.append(
            json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        )
        if self.server.hold:
            self.server.hold.wait(30)
        with contextlib.suppress(OSError):
            self.send_response(200)
            self.end_headers()

    def log_message(self, *_: object) -> None:
        pass


class Api:
    """One API process."""

    def __init__(
        self, stack: "Stack", application: str = "tests.support.crashing_api:app"
    ) -> None:
        self._application = application
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}/api/v1"
        self._stack = stack
        self.start()

    def start(self) -> None:
        loop = ["--loop", "asyncio:SelectorEventLoop"] if sys.platform == "win32" else []
        self.process = self._stack.spawn(
            "uvicorn", self._application, "--port", str(self.port), *loop,
            "--log-level", "warning",
        )

    def wait_ready(self) -> "Api":
        def ready() -> bool:
            assert self.process.poll() is None, self._stack.log()
            with contextlib.suppress(httpx.HTTPError):
                return httpx.get(f"{self.url[:-7]}/ready").status_code == 200
            return False

        eventually(ready)
        return self


class Stack:
    def __init__(
        self, *, use_cable: bool = True, durable: bool = False, **settings: object
    ) -> None:
        """`durable` waits for the disk at each commit, which only benchmarks need."""
        self._use_cable, self._durable = use_cable, durable
        self.settings = {
            "attempt_lease_seconds": 60, "lease_sweep_seconds": 0.2, "outbox_poll_seconds": 0.2
        } | settings
        self._url = make_url(get_settings().database_url).set(drivername="postgresql+psycopg")
        self._name = f"atlas_stack_{uuid.uuid4().hex[:12]}"
        self._processes: list[subprocess.Popen] = []
        self._log = tempfile.TemporaryFile()  # noqa: SIM115 - closed in __exit__

    def __enter__(self) -> Self:
        self._administer(f"CREATE DATABASE {self._name}")
        if not self._durable:
            self._administer(f"ALTER DATABASE {self._name} SET synchronous_commit = off")
        self.engine = create_engine(self._url.set(database=self._name), pool_size=2)
        Base.metadata.create_all(self.engine)
        self.cable = Cable(self._url.host, self._url.port or 5432)
        self.receiver = Receiver()
        self._seed()
        return self

    def __exit__(self, *_: object) -> None:
        for process in self._processes:
            process.kill()
        for process in self._processes:
            process.wait()
        self.receiver.shutdown()
        self.receiver.server_close()
        self.cable.close()
        self.engine.dispose()
        self._administer(f"DROP DATABASE {self._name} WITH (FORCE)")
        self._log.close()

    def _administer(self, statement: str) -> None:
        engine = create_engine(self._url, isolation_level="AUTOCOMMIT")
        with engine.connect() as connection:
            connection.execute(text(statement))
        engine.dispose()

    def _seed(self) -> None:
        with Session(self.engine) as session, session.begin():
            tenant = uuid.UUID(admin.create_tenant(session, "acme"))
            project = uuid.UUID(admin.create_project(session, tenant, "support"))
            admin.create_agent(session, project, "refund-bot")
            admin.set_policy(session, project, "payments.refund", POLICY)
            admin.create_webhook(
                session, project, f"http://127.0.0.1:{self.receiver.server_port}/"
            )
            key = admin.create_key(session, project, "test")
            user, password = admin.create_user(session, tenant, "sam@acme.test").split()
            admin.set_role(session, project, uuid.UUID(user), Role.OPERATOR)
        self.agent = {"Authorization": f"Bearer {key}"}
        self._credentials = {"email": "sam@acme.test", "password": password}

    def sign_in(self, api: Api) -> dict[str, str]:
        reply = httpx.post(f"{api.url}/sessions", json=self._credentials, timeout=30)
        return {"Authorization": f"Bearer {reply.json()['token']}"}

    def spawn(self, module: str, *arguments: str) -> subprocess.Popen:
        url = self._url.set(drivername="postgresql+psycopg_async", database=self._name)
        if self._use_cable:
            url = url.set(host="127.0.0.1", port=self.cable.port)
        environment = os.environ | {
            f"ATLAS_{name.upper()}": str(value) for name, value in self.settings.items()
        } | {"ATLAS_DATABASE_URL": url.render_as_string(hide_password=False)}
        process = subprocess.Popen(
            [sys.executable, "-m", module, *arguments],
            cwd=SERVER, env=environment, stdout=self._log, stderr=self._log,
        )
        self._processes.append(process)
        return process

    def start_worker(self) -> subprocess.Popen:
        return self.spawn("app.workers")

    def log(self) -> str:
        with open(self._log.fileno(), "rb", closefd=False) as log:
            log.seek(0)
            return log.read()[-4000:].decode(errors="replace")

    def sql(self, statement: str, **parameters: object) -> list:
        with self.engine.begin() as connection:
            result = connection.execute(text(statement), parameters)
            return list(result.all()) if result.returns_rows else []

    def check_invariants(self) -> None:
        for problem, query in INVARIANTS.items():
            assert self.sql(query) == [], problem


def refund(amount: int = 1000, key: str | None = None) -> dict:
    return {
        "name": "payments.refund",
        "operation_key": key or uuid.uuid4().hex,
        "agent": "refund-bot",
        "resource": {"type": "invoice", "id": "INV-104"},
        "input": {"amount": amount},
    }


def eventually(check: Callable[[], object], seconds: float = 30) -> None:
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "It did not happen in time"
        time.sleep(0.05)


@contextlib.contextmanager
def clients(api: Api, headers: dict[str, str]) -> Iterator[httpx.Client]:
    limits = httpx.Limits(max_connections=None)
    with httpx.Client(base_url=api.url, headers=headers, timeout=60, limits=limits) as http:
        yield http


def _free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as server:
        return server.getsockname()[1]
