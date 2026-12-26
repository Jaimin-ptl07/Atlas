"""Credential verification and tenant/project scope resolution."""

from app.shared.auth.dependencies import PrincipalDep, authenticate
from app.shared.auth.principal import Principal

__all__ = ["Principal", "PrincipalDep", "authenticate"]
