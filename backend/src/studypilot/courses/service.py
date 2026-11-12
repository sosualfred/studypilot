"""Courses (API.md 3.3). Every query is scoped to the user; another user's course is a 404."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.core.errors import Conflict, FieldError, NotFound, ValidationFailed
from studypilot.core.time import utc_now
from studypilot.courses.events import CourseCreated
from studypilot.courses.models import Course, InstitutionProfile
from studypilot.courses.schemas import CourseIn, CoursePatch, TermInfo
from studypilot.events import emit, new_event

DEFAULT_INSTITUTION = "concordia"
DUPLICATE = "uq_courses_user_id_code_term"


async def _default_profile(db: AsyncSession) -> InstitutionProfile:
    profile = await db.scalar(
        select(InstitutionProfile).where(
            InstitutionProfile.user_id.is_(None), InstitutionProfile.key == DEFAULT_INSTITUTION
        )
    )
    if profile is None:  # migration 0002 seeds it
        raise RuntimeError("the concordia institution profile is missing; run just migrate")
    return profile


async def _check_letter(db: AsyncSession, profile_id: UUID, letter: str | None) -> None:
    if letter is None:
        return
    profile = await db.get_one(InstitutionProfile, profile_id)
    letters = [step.letter for step in profile.grading_scale]
    if letter not in letters:
        message = f"must be one of {', '.join(letters)}"
        raise ValidationFailed(errors=[FieldError(field="target_letter", message=message)])


def _duplicate(error: IntegrityError) -> bool:
    return DUPLICATE in str(error.orig)


async def list_courses(db: AsyncSession, user_id: UUID) -> list[Course]:
    """Active courses, newest term first."""
    query = (
        select(Course)
        .where(Course.user_id == user_id, Course.archived_at.is_(None))
        .order_by(Course.term.desc(), Course.code)
    )
    return list(await db.scalars(query))


async def get_course(db: AsyncSession, user_id: UUID, course_id: UUID) -> Course:
    course = await db.scalar(
        select(Course).where(
            Course.id == course_id, Course.user_id == user_id, Course.archived_at.is_(None)
        )
    )
    if course is None:
        raise NotFound("Course not found.")
    return course


async def create_course(db: AsyncSession, user_id: UUID, data: CourseIn) -> Course:
    """Insert the course and emit CourseCreated; 409 when (code, term) already exists."""
    try:
        async with db.begin():
            profile = await _default_profile(db)
            await _check_letter(db, profile.id, data.target_letter)
            course = Course(user_id=user_id, institution_profile_id=profile.id, **data.model_dump())
            db.add(course)
            await db.flush()
            event = CourseCreated(course_id=course.id, code=course.code, term=course.term)
            await emit(db, new_event(event, aggregate_id=course.id, user_id=user_id))
    except IntegrityError as e:
        if _duplicate(e):
            raise Conflict(f"{data.code} for {data.term} already exists.") from None
        raise
    return course


async def update_course(
    db: AsyncSession, user_id: UUID, course_id: UUID, patch: CoursePatch
) -> Course:
    changes: dict[str, Any] = patch.model_dump(exclude_unset=True)
    for required in ("code", "term"):
        if required in changes and changes[required] is None:
            raise ValidationFailed(errors=[FieldError(field=required, message="cannot be null")])
    try:
        async with db.begin():
            course = await get_course(db, user_id, course_id)
            if "target_letter" in changes:
                await _check_letter(db, course.institution_profile_id, changes["target_letter"])
            for field, value in changes.items():
                setattr(course, field, value)
            await db.flush()
    except IntegrityError as e:
        if _duplicate(e):
            raise Conflict("Another course already has this code and term.") from None
        raise
    return course


async def archive_course(db: AsyncSession, user_id: UUID, course_id: UUID) -> None:
    async with db.begin():
        course = await get_course(db, user_id, course_id)
        course.archived_at = utc_now()


@dataclass(frozen=True)
class CourseBrief:
    id: UUID
    code: str
    title: str | None
    timezone: str  # the institution's default zone


async def course_briefs(db: AsyncSession, user_id: UUID) -> list[CourseBrief]:
    """The user's active courses with their institution's timezone, for extraction context."""
    rows = await db.execute(
        select(Course.id, Course.code, Course.title, InstitutionProfile.default_timezone)
        .join(InstitutionProfile, Course.institution_profile_id == InstitutionProfile.id)
        .where(Course.user_id == user_id, Course.archived_at.is_(None))
        .order_by(Course.code)
    )
    return [CourseBrief(*row) for row in rows]


async def known_terms(db: AsyncSession, user_id: UUID) -> list[TermInfo]:
    """Term dates from the institution profiles of the user's courses (Concordia by default)."""
    profiles = await db.scalars(
        select(InstitutionProfile).where(
            (InstitutionProfile.user_id.is_(None)) | (InstitutionProfile.user_id == user_id)
        )
    )
    return sorted({t.key: t for p in profiles for t in p.terms}.values(), key=lambda t: t.starts_on)
