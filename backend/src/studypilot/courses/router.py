"""Courses, basic (API.md 3.3)."""

from uuid import UUID

from fastapi import APIRouter, Response

from studypilot.auth.deps import DB, CurrentUser
from studypilot.courses import service
from studypilot.courses.schemas import CourseIn, CourseOut, CoursePatch

router = APIRouter(tags=["courses"])


@router.get("/courses")
async def list_courses(auth: CurrentUser, db: DB) -> list[CourseOut]:
    async with db.begin():
        courses = await service.list_courses(db, auth.user.id)
    return [CourseOut.model_validate(c) for c in courses]


@router.post("/courses", status_code=201)
async def create_course(auth: CurrentUser, data: CourseIn, db: DB) -> CourseOut:
    return CourseOut.model_validate(await service.create_course(db, auth.user.id, data))


@router.patch("/courses/{course_id}")
async def update_course(
    auth: CurrentUser, course_id: UUID, patch: CoursePatch, db: DB
) -> CourseOut:
    return CourseOut.model_validate(await service.update_course(db, auth.user.id, course_id, patch))


@router.delete("/courses/{course_id}", status_code=204)
async def archive_course(auth: CurrentUser, course_id: UUID, db: DB) -> Response:
    await service.archive_course(db, auth.user.id, course_id)
    return Response(status_code=204)
