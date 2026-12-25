"""Aggregates module routers under /api/v1. Modules register here."""

from fastapi import APIRouter

router = APIRouter(prefix="/api/v1")
