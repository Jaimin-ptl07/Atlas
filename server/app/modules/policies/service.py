import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.policies.evaluator import Decision, Facts, Rule, Verdict, evaluate
from app.modules.policies.models import Policy, PolicyVersion


class PolicyExistsError(Exception):
    pass


class PolicyNotFoundError(Exception):
    pass


class PolicyVersionConflictError(Exception):
    """Someone published a version since the caller last looked."""

    def __init__(self, current_version: int) -> None:
        super().__init__(f"The current version is {current_version}")
        self.current_version = current_version


@dataclass(frozen=True, slots=True)
class PolicyVerdict:
    verdict: Verdict
    policy_id: uuid.UUID | None
    version_id: uuid.UUID | None
    version: int | None


async def evaluate_policy(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    project_id: uuid.UUID,
    action_name: str,
    facts: Facts,
) -> PolicyVerdict:
    """Decide with the policy version that is current now."""
    current = await session.scalar(
        select(PolicyVersion)
        .join(
            Policy,
            (Policy.id == PolicyVersion.policy_id)
            & (Policy.current_version == PolicyVersion.version),
        )
        .where(
            Policy.tenant_id == tenant_id,
            Policy.project_id == project_id,
            Policy.action_name == action_name,
        )
    )
    if current is None:
        reason = "No policy exists for this action name."
        return PolicyVerdict(Verdict(Decision.DENY, reason), None, None, None)
    rules = [Rule.model_validate(rule) for rule in current.rules]
    return PolicyVerdict(evaluate(rules, facts), current.policy_id, current.id, current.version)


class PolicyService:
    """Policies of one project."""

    def __init__(
        self, session: AsyncSession, tenant_id: uuid.UUID, project_id: uuid.UUID
    ) -> None:
        self._session, self._tenant_id, self._project_id = session, tenant_id, project_id

    async def create(
        self, action_name: str, rules: list[Rule], created_by: uuid.UUID | None
    ) -> tuple[Policy, PolicyVersion]:
        policy = await self._session.scalar(
            insert(Policy)
            .values(
                tenant_id=self._tenant_id,
                project_id=self._project_id,
                action_name=action_name,
                current_version=1,
            )
            .on_conflict_do_nothing(constraint="uq_policies_action_name")
            .returning(Policy)
        )
        if policy is None:
            raise PolicyExistsError
        version = self._add_version(policy, rules, created_by)
        await self._session.commit()
        await self._session.refresh(version)
        return policy, version

    async def publish(
        self,
        policy_id: uuid.UUID,
        rules: list[Rule],
        *,
        base_version: int,
        created_by: uuid.UUID | None,
    ) -> tuple[Policy, PolicyVersion]:
        policy = await self._session.scalar(
            self._policies().where(Policy.id == policy_id).with_for_update()
        )
        if policy is None:
            raise PolicyNotFoundError
        if policy.current_version != base_version:
            raise PolicyVersionConflictError(policy.current_version)
        policy.current_version += 1
        version = self._add_version(policy, rules, created_by)
        await self._session.commit()
        await self._session.refresh(version)
        return policy, version

    async def list_all(self) -> Sequence[Policy]:
        return (await self._session.scalars(self._policies().order_by(Policy.action_name))).all()

    async def get(self, policy_id: uuid.UUID) -> tuple[Policy, Sequence[PolicyVersion]]:
        """The policy and all its versions, newest first."""
        policy = await self._session.scalar(self._policies().where(Policy.id == policy_id))
        if policy is None:
            raise PolicyNotFoundError
        versions = await self._session.scalars(
            select(PolicyVersion)
            .where(PolicyVersion.policy_id == policy.id)
            .order_by(PolicyVersion.version.desc())
        )
        return policy, versions.all()

    def _policies(self):
        return select(Policy).where(
            Policy.tenant_id == self._tenant_id, Policy.project_id == self._project_id
        )

    def _add_version(
        self, policy: Policy, rules: list[Rule], created_by: uuid.UUID | None
    ) -> PolicyVersion:
        version = PolicyVersion(
            tenant_id=self._tenant_id,
            project_id=self._project_id,
            policy_id=policy.id,
            version=policy.current_version,
            rules=[rule.model_dump(mode="json") for rule in rules],
            created_by=created_by,
        )
        self._session.add(version)
        return version
