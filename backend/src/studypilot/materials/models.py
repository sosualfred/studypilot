"""Materials (DATA_MODEL.md 5): uploaded course files. Chunks arrive with ingestion (M-05)."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column

from studypilot.core.db import PK, Base, CreatedAt, StrEnumType, UpdatedAt, UserId, enum_check


class MaterialKind(StrEnum):
    lecture = "lecture"
    notes = "notes"
    assignment = "assignment"
    past_exam = "past_exam"
    worked_example = "worked_example"
    outline = "outline"
    reading = "reading"
    other = "other"


class AssignmentStatus(StrEnum):
    active = "active"
    submitted = "submitted"


class MaterialStatus(StrEnum):
    uploaded = "uploaded"
    ingesting = "ingesting"
    indexed = "indexed"
    failed = "failed"


class Material(Base):
    __tablename__ = "materials"
    __table_args__ = (
        enum_check("kind", MaterialKind),
        enum_check("assignment_status", AssignmentStatus),
        enum_check("status", MaterialStatus),
        CheckConstraint(
            "(kind = 'assignment') = (assignment_status IS NOT NULL)", name="assignment_has_status"
        ),
        Index(None, "user_id", "course_id", "created_at"),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    kind: Mapped[MaterialKind] = mapped_column(StrEnumType(MaterialKind))
    assignment_status: Mapped[AssignmentStatus | None] = mapped_column(
        StrEnumType(AssignmentStatus)
    )
    title: Mapped[str]
    storage_key: Mapped[str]
    mime: Mapped[str]
    size_bytes: Mapped[int]
    page_count: Mapped[int | None]  # PDF pages or PPTX slides; DOCX and text have none
    status: Mapped[MaterialStatus] = mapped_column(StrEnumType(MaterialStatus))
    error_code: Mapped[str | None]
    parser_version: Mapped[str | None]  # the Docling version used (M-05)
    archived_at: Mapped[datetime | None]  # archived materials are hidden; their chunks stay
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]
