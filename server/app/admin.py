"""Create tenants, projects, agents, keys, people, and policies.

``python -m app.admin --help`` lists the commands.

Runs next to the database until the console manages these.
"""

import argparse
import json
import secrets
import uuid
from pathlib import Path

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.model_registry  # noqa: F401 - register every table
from app.modules.notifications import Webhook
from app.modules.policies.evaluator import Rules
from app.modules.policies.models import Policy, PolicyVersion
from app.shared.auth.credentials import generate_api_key
from app.shared.auth.models import (
    Agent,
    ApiKey,
    Project,
    ProjectMember,
    Tenant,
    User,
    UserSession,
)
from app.shared.auth.passwords import hash_password
from app.shared.auth.principal import Role
from app.shared.auth.sessions import normalize_email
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


def create_user(session: Session, tenant_id: uuid.UUID, email: str) -> str:
    """Return the user ID and a generated password, which cannot be shown again."""
    if session.get(Tenant, tenant_id) is None:
        raise SystemExit("No such tenant.")
    password = secrets.token_urlsafe(18)
    user = User(
        tenant_id=tenant_id, email=normalize_email(email), password_hash=hash_password(password)
    )
    session.add(user)
    session.flush()
    return f"{user.id} {password}"


def set_role(session: Session, project_id: uuid.UUID, user_id: uuid.UUID, role: Role) -> str:
    project = _project(session, project_id)
    user = session.get(User, user_id)
    if user is None or user.tenant_id != project.tenant_id:
        raise SystemExit("No such user in this project's tenant.")
    session.merge(
        ProjectMember(
            tenant_id=project.tenant_id, project_id=project.id, user_id=user.id, role=role
        )
    )
    session.flush()
    return f"{user.email} is {role} of {project.name}"


def remove_role(session: Session, project_id: uuid.UUID, user_id: uuid.UUID) -> str:
    member = session.get(ProjectMember, (project_id, user_id))
    if member is None:
        raise SystemExit("This user has no role in this project.")
    session.delete(member)
    session.flush()
    return f"Removed {user_id}"


def reset_password(session: Session, user_id: uuid.UUID) -> str:
    """Return a new generated password. Ends the person's sessions."""
    user = _user(session, user_id)
    password = secrets.token_urlsafe(18)
    user.password_hash = hash_password(password)
    _end_sessions(session, user_id)
    return password


def disable_user(session: Session, user_id: uuid.UUID) -> str:
    """The person can no longer sign in. Their past decisions stay."""
    user = _user(session, user_id)
    user.disabled_at = user.disabled_at or func.now()
    _end_sessions(session, user_id)
    return f"Disabled {user_id}"


def _user(session: Session, user_id: uuid.UUID) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise SystemExit("No such user.")
    return user


def _end_sessions(session: Session, user_id: uuid.UUID) -> None:
    session.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=func.now())
    )
    session.flush()


def set_policy(
    session: Session, project_id: uuid.UUID, action_name: str, rules: list[dict]
) -> str:
    """Publish rules for an action name, as a new version if it has a policy."""
    project = _project(session, project_id)
    policy = session.scalar(
        select(Policy)
        .where(Policy.project_id == project.id, Policy.action_name == action_name)
        .with_for_update()
    )
    if policy is None:
        policy = Policy(
            tenant_id=project.tenant_id,
            project_id=project.id,
            action_name=action_name,
            current_version=1,
        )
        session.add(policy)
        session.flush()
    else:
        policy.current_version += 1
    checked = TypeAdapter(Rules).validate_python(rules)
    session.add(
        PolicyVersion(
            tenant_id=project.tenant_id,
            project_id=project.id,
            policy_id=policy.id,
            version=policy.current_version,
            rules=[rule.model_dump(mode="json") for rule in checked],
        )
    )
    session.flush()
    return f"{action_name} version {policy.current_version}"


def create_webhook(session: Session, project_id: uuid.UUID, url: str) -> str:
    """Return the webhook ID and its signing secret, which is not shown again."""
    project = _project(session, project_id)
    secret = f"whsec_{secrets.token_urlsafe(32)}"
    webhook = Webhook(
        tenant_id=project.tenant_id, project_id=project.id, url=url, signing_secret=secret
    )
    session.add(webhook)
    session.flush()
    return f"{webhook.id} {secret}"


def disable_webhook(session: Session, webhook_id: uuid.UUID) -> str:
    webhook = session.get(Webhook, webhook_id)
    if webhook is None:
        raise SystemExit("No such webhook.")
    webhook.disabled_at = webhook.disabled_at or func.now()
    session.flush()
    return f"Disabled {webhook_id}"


def _url(value: str) -> str:
    if not value.startswith(("http://", "https://")) or len(value) > 2000:
        raise argparse.ArgumentTypeError("must start with http:// or https://")
    return value


def _rules_file(path: str) -> list[dict]:
    try:
        rules = json.loads(Path(path).read_text(encoding="utf-8"))
        TypeAdapter(Rules).validate_python(rules)
    except (OSError, ValueError, ValidationError) as exc:
        raise argparse.ArgumentTypeError(f"not a valid rules file: {exc}") from None
    return rules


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
        ("create-user", create_user, "tenant_id"),
    ):
        sub = commands.add_parser(command)
        if parent:
            sub.add_argument(parent, type=uuid.UUID)
        sub.add_argument("email" if function is create_user else "name", type=_name)
        sub.set_defaults(function=function)
    revoke = commands.add_parser("revoke-key")
    revoke.add_argument("key_id", type=uuid.UUID, help="the 32 characters after 'atlas_'")
    revoke.set_defaults(function=revoke_key)

    role = commands.add_parser("set-role")
    role.add_argument("project_id", type=uuid.UUID)
    role.add_argument("user_id", type=uuid.UUID)
    role.add_argument("role", type=Role, choices=list(Role))
    role.set_defaults(function=set_role)
    unrole = commands.add_parser("remove-role")
    unrole.add_argument("project_id", type=uuid.UUID)
    unrole.add_argument("user_id", type=uuid.UUID)
    unrole.set_defaults(function=remove_role)
    for command, function in (("reset-password", reset_password), ("disable-user", disable_user)):
        sub = commands.add_parser(command)
        sub.add_argument("user_id", type=uuid.UUID)
        sub.set_defaults(function=function)

    policy = commands.add_parser("set-policy")
    policy.add_argument("project_id", type=uuid.UUID)
    policy.add_argument("action_name", type=_name)
    policy.add_argument("rules", type=_rules_file, help="a JSON file with a list of rules")
    policy.set_defaults(function=set_policy)

    webhook = commands.add_parser("create-webhook")
    webhook.add_argument("project_id", type=uuid.UUID)
    webhook.add_argument("url", type=_url)
    webhook.set_defaults(function=create_webhook)
    disable = commands.add_parser("disable-webhook")
    disable.add_argument("webhook_id", type=uuid.UUID)
    disable.set_defaults(function=disable_webhook)

    arguments = vars(parser.parse_args(argv))
    function = arguments.pop("function")
    try:
        with Session(get_engine()) as session, session.begin():
            result = function(session, **arguments)
    except IntegrityError:
        raise SystemExit("That name or email is already used.") from None
    print(result)


if __name__ == "__main__":
    main()
