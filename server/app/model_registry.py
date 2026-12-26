"""Importing this module registers every ORM model on Base.metadata.

Alembic and the test suite rely on it: add each new module's models here.
"""

import app.legacy.documents.models
import app.modules.actions
import app.modules.attempts
import app.modules.audit
import app.shared.auth.models  # noqa: F401
