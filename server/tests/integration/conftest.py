"""Integration fixtures: real PostgreSQL, real async SQLAlchemy, no mocks.

Tests run against a DEDICATED database (atlas_test), created and dropped
once per session. The developer's atlas database is never touched except by
administrative CREATE/DROP DATABASE statements — schema changes in the
dev database are owned by Alembic migrations alone.
"""

import os
import uuid

import httpx
import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

import app.model_registry  # noqa: F401 - register ORM models on Base.metadata
from app.shared.auth import Role
from app.shared.config import get_settings
from app.shared.database.base import Base
from app.shared.database.session import get_db

# Overridable so independent test groups can run at the same time, each
# against its own database (the fixtures drop and recreate it per test).
TEST_DB = os.environ.get("ATLAS_TEST_DB", "atlas_test")


# On small tables DELETE is far faster than TRUNCATE, which makes new files for every
# table and index. The replica role skips foreign keys, so the order does not matter;
# it lasts for this transaction only, and every table is emptied.
CLEAN = """
DO $$
DECLARE name text;
BEGIN
    SET LOCAL session_replication_role = replica;
    FOR name IN SELECT quote_ident(tablename) FROM pg_tables WHERE schemaname = 'public' LOOP
        EXECUTE 'DELETE FROM ' || name;
    END LOOP;
    FOR name IN SELECT quote_ident(sequencename) FROM pg_sequences WHERE schemaname = 'public' LOOP
        EXECUTE 'ALTER SEQUENCE ' || name || ' RESTART';
    END LOOP;
END $$
"""


def _to_sync_url(url: str) -> str:
    """Alembic/seed/admin tooling runs sync — same driver, sync adapter."""
    return url.replace("+psycopg_async", "+psycopg")


def _admin_url() -> str:
    return _to_sync_url(get_settings().database_url)


def _database_url(database: str, *, sync: bool) -> str:
    settings_url = get_settings().database_url if not sync else _to_sync_url(get_settings().database_url)
    base = create_engine(_to_sync_url(settings_url)).url.render_as_string(hide_password=False)
    return base.rsplit("/", 1)[0] + f"/{database}"


@pytest.fixture(scope="session")
def admin_engine() -> Engine:
    """Connection to the settings database — for admin statements only."""
    engine = create_engine(_admin_url(), pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - any failure means "DB unavailable"
        pytest.skip(f"PostgreSQL not reachable: {exc}")
    return engine


@pytest.fixture(scope="session")
def test_database(admin_engine: Engine) -> str:
    """Create the isolated database and its schema once per session.

    CREATE/DROP DATABASE costs seconds; per-test isolation comes from the
    CLEAN in db_session instead.
    """
    with admin_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {TEST_DB}"))
        # Do not wait for the disk at each commit. Only a crash of PostgreSQL itself
        # could tell the difference, and no test does that.
        conn.execute(text(f"ALTER DATABASE {TEST_DB} SET synchronous_commit = off"))

    # Test-setup schema creation; the application itself never does this.
    engine = create_engine(_database_url(TEST_DB, sync=True))
    Base.metadata.create_all(engine)
    engine.dispose()
    yield TEST_DB

    with admin_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))


@pytest.fixture
async def pg_engine(test_database: str) -> AsyncEngine:
    """Async engine bound to the isolated test database (one per event loop)."""
    engine = create_async_engine(_database_url(test_database, sync=False))
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(pg_engine: AsyncEngine) -> AsyncSession:
    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False)
    session = factory()

    # Each test starts from clean tables (identifiers reset too).
    await session.execute(text(CLEAN))
    await session.commit()

    yield session
    await session.close()


@pytest.fixture
def fake_storage():
    from tests.doubles import InMemoryStorage

    return InMemoryStorage()


@pytest.fixture
def fake_queue():
    from tests.doubles import FakeQueue

    return FakeQueue()


@pytest.fixture
async def client(db_session: AsyncSession, fake_storage, fake_queue):
    """Async API client: this test's session + in-memory storage/queue."""
    from app.legacy.documents.queueing.redis_queue import get_job_queue
    from app.legacy.documents.storage.s3 import get_object_storage
    from app.main import app

    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_object_storage] = lambda: fake_storage
    app.dependency_overrides[get_job_queue] = lambda: fake_queue
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
async def api(pg_engine: AsyncEngine, db_session: AsyncSession):
    """API client that opens one session per request, as production does."""
    from app.main import app

    factory = async_sessionmaker(bind=pg_engine, expire_on_commit=False)

    async def _get_db():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = _get_db
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1") as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def cheap_passwords(monkeypatch):
    """The real cost, covered by unit tests, would dominate every test here."""
    monkeypatch.setattr("app.shared.auth.passwords._N", 2)


@pytest.fixture
def new_project(db_session: AsyncSession):
    """Create a tenant, project, agent, and key; return the request headers and IDs."""
    from app import admin

    async def create(
        name: str = "acme",
        agent: str = "refund-bot",
        policies: dict[str, list] | None = None,
    ) -> dict:
        """`policies` maps action names to rules. By default refunds are allowed."""
        def build(session):
            tenant_id = admin.create_tenant(session, name)
            project_id = admin.create_project(session, uuid.UUID(tenant_id), "support")
            agent_id = admin.create_agent(session, uuid.UUID(project_id), agent)
            key = admin.create_key(session, uuid.UUID(project_id), "test")
            allow = {"payments.refund": [{"decision": "allow", "reason": "Small refunds."}]}
            for action_name, rules in (allow if policies is None else policies).items():
                admin.set_policy(session, uuid.UUID(project_id), action_name, rules)
            return {
                "headers": {"Authorization": f"Bearer {key}"},
                "tenant_id": tenant_id,
                "project_id": project_id,
                "agent_id": agent_id,
                "key": key,
                "key_id": uuid.UUID(key.split("_")[1]),
            }

        project = await db_session.run_sync(build)
        await db_session.commit()
        return project

    return create


@pytest.fixture
def new_person(api, db_session: AsyncSession):
    """Create a person with a role, sign in, and return the request headers."""
    from app import admin

    async def create(project: dict, role: str, email: str = "sam@acme.test") -> dict:
        def build(session):
            tenant_id = uuid.UUID(project["tenant_id"])
            user_id, password = admin.create_user(session, tenant_id, email).split()
            admin.set_role(
                session, uuid.UUID(project["project_id"]), uuid.UUID(user_id), Role(role)
            )
            return user_id, password

        user_id, password = await db_session.run_sync(build)
        await db_session.commit()
        response = await api.post("/sessions", json={"email": email, "password": password})
        assert response.status_code == 201
        return {
            "headers": {"Authorization": f"Bearer {response.json()['token']}"},
            "user_id": user_id,
            "email": email,
            "password": password,
        }

    return create
