"""Aggregates module routers under /api/v1. Modules register here."""

from fastapi import APIRouter

from app.api.v1.agents import router as agents_router
from app.api.v1.project import router as project_router
from app.api.v1.sessions import router as sessions_router
from app.modules.actions import router as actions_router
from app.modules.approvals.api import router as approvals_router
from app.modules.attempts import router as attempts_router
from app.modules.notifications.api import router as deliveries_router
from app.modules.policies import router as policies_router
from app.modules.reconciliation.api import router as reconciliation_router

router = APIRouter(prefix="/api/v1")
router.include_router(actions_router)
router.include_router(attempts_router)
router.include_router(agents_router)
router.include_router(approvals_router)
router.include_router(policies_router)
router.include_router(project_router)
router.include_router(sessions_router)
router.include_router(reconciliation_router)
router.include_router(deliveries_router)
