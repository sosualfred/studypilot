"""Materials API models (API.md 4)."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from studypilot.materials.models import AssignmentStatus, MaterialKind, MaterialStatus

Title = Annotated[str, Field(min_length=1, max_length=200)]


class MaterialOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    course_id: UUID
    kind: MaterialKind
    assignment_status: AssignmentStatus | None
    title: str
    mime: str
    size_bytes: int
    page_count: int | None
    status: MaterialStatus
    error_code: str | None
    created_at: datetime


class MaterialPatch(BaseModel):
    """Omitted fields stay. An assignment always has a status: it defaults to active, and other
    kinds have none."""

    model_config = ConfigDict(extra="forbid")

    kind: MaterialKind | None = None
    assignment_status: AssignmentStatus | None = None
    title: Title | None = None
