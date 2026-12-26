"""Aggregates module routers under /api/v1. Modules register here."""

from fastapi import APIRouter

from app.api.v1.agents import router as agents_router
from app.modules.actions import router as actions_router
from app.modules.attempts import router as attempts_router

router = APIRouter(prefix="/api/v1")
router.include_router(actions_router)
router.include_router(attempts_router)
router.include_router(agents_router)
