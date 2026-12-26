"""Create tenants, projects, agents, and API keys: ``python -m app.admin --help``.

Runs next to the database until the console manages these.
"""

import argparse
import uuid

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.model_registry  # noqa: F401 - register every table
from app.shared.auth.api_keys import generate_api_key
from app.shared.auth.models import Agent, ApiKey, Project, Tenant
from app.shared.database.session import get_engine


def _project(session: Session, project_id: uuid.UUID) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise SystemExit("No such project.")
    return project


def create_tenant(session: Session, name: str) -> str:
    tenant = Tenant(name=name)
    session.add(tenant)
    session.flush()
    return str(tenant.id)


def create_project(session: Session, tenant_id: uuid.UUID, name: str) -> str:
    if session.get(Tenant, tenant_id) is None:
        raise SystemExit("No such tenant.")
    project = Project(tenant_id=tenant_id, name=name)
    session.add(project)
    session.flush()
    return str(project.id)


def create_agent(session: Session, project_id: uuid.UUID, name: str) -> str:
    project = _project(session, project_id)
    agent = Agent(tenant_id=project.tenant_id, project_id=project.id, name=name)
    session.add(agent)
    session.flush()
    return str(agent.id)


def create_key(session: Session, project_id: uuid.UUID, name: str) -> str:
    """Return the full key. It cannot be shown again."""
    project = _project(session, project_id)
    key_id, full_key, secret_hash = generate_api_key()
    session.add(
        ApiKey(
            id=key_id,
            tenant_id=project.tenant_id,
            project_id=project.id,
            name=name,
            secret_hash=secret_hash,
        )
    )
    session.flush()
    return full_key


def revoke_key(session: Session, key_id: uuid.UUID) -> str:
    key = session.get(ApiKey, key_id)
    if key is None:
        raise SystemExit("No such key.")
    if key.revoked_at is None:
        key.revoked_at = func.now()
        session.flush()
    return f"Revoked {key_id}"


def _name(value: str) -> str:
    if not 1 <= len(value) <= 200:
        raise argparse.ArgumentTypeError("must have 1 to 200 characters")
    return value


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.admin")
    commands = parser.add_subparsers(required=True)
    for command, function, parent in (
        ("create-tenant", create_tenant, None),
        ("create-project", create_project, "tenant_id"),
        ("create-agent", create_agent, "project_id"),
        ("create-key", create_key, "project_id"),
    ):
        sub = commands.add_parser(command)
        if parent:
            sub.add_argument(parent, type=uuid.UUID)
        sub.add_argument("name", type=_name)
        sub.set_defaults(function=function)
    revoke = commands.add_parser("revoke-key")
    revoke.add_argument("key_id", type=uuid.UUID, help="the 32 characters after 'atlas_'")
    revoke.set_defaults(function=revoke_key)

    arguments = vars(parser.parse_args(argv))
    function = arguments.pop("function")
    try:
        with Session(get_engine()) as session, session.begin():
            result = function(session, **arguments)
    except IntegrityError:
        raise SystemExit("That name is already used here.") from None
    print(result)


if __name__ == "__main__":
    main()
