"""Imports every module's ORM models, so Base.metadata is complete.

SQLAlchemy resolves foreign keys (`users.id`, `courses.id`) at flush time, so every process that
writes rows imports this first: the API, the worker, Alembic and the tests.
"""

from studypilot.ai import models as ai_models
from studypilot.auth import models as auth_models
from studypilot.calendar import models as calendar_models
from studypilot.capture import models as capture_models
from studypilot.courses import models as courses_models
from studypilot.events import models as events_models
from studypilot.learning import models as learning_models
from studypilot.materials import models as materials_models
from studypilot.practice import models as practice_models

__all__ = [
    "ai_models",
    "auth_models",
    "calendar_models",
    "capture_models",
    "courses_models",
    "events_models",
    "learning_models",
    "materials_models",
    "practice_models",
]
