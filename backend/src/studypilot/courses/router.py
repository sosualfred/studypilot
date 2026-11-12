"""Courses (API.md 3.3), grading schemes, results and projections (API.md 4.1)."""

from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from studypilot.auth.deps import DB, CurrentUser
from studypilot.courses import service
from studypilot.courses.models import GradeComponent
from studypilot.courses.schemas import (
    Assumption,
    ComponentOut,
    CourseIn,
    CourseOut,
    CoursePatch,
    GradingSchemeIn,
    GradingSchemeOut,
    ProjectionOut,
    ResultIn,
    ResultOut,
    ResultPatch,
)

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


def _scheme_out(rows: list[GradeComponent]) -> GradingSchemeOut:
    return GradingSchemeOut(components=[ComponentOut.model_validate(r) for r in rows])


@router.get("/courses/{course_id}/grading-scheme")
async def get_grading_scheme(auth: CurrentUser, course_id: UUID, db: DB) -> GradingSchemeOut:
    async with db.begin():
        return _scheme_out(await service.grading_scheme(db, auth.user.id, course_id))


@router.put("/courses/{course_id}/grading-scheme")
async def set_grading_scheme(
    auth: CurrentUser, course_id: UUID, data: GradingSchemeIn, db: DB
) -> GradingSchemeOut:
    """Replace the scheme. Non-bonus weights must add up to 100."""
    return _scheme_out(await service.set_grading_scheme(db, auth.user.id, course_id, data))


@router.get("/courses/{course_id}/results")
async def list_results(auth: CurrentUser, course_id: UUID, db: DB) -> list[ResultOut]:
    async with db.begin():
        rows = await service.list_results(db, auth.user.id, course_id)
    return [ResultOut.model_validate(r) for r in rows]


@router.post("/courses/{course_id}/results", status_code=201)
async def record_result(auth: CurrentUser, course_id: UUID, data: ResultIn, db: DB) -> ResultOut:
    return ResultOut.model_validate(await service.record_result(db, auth.user.id, course_id, data))


@router.patch("/results/{result_id}")
async def update_result(
    auth: CurrentUser, result_id: UUID, patch: ResultPatch, db: DB
) -> ResultOut:
    return ResultOut.model_validate(await service.update_result(db, auth.user.id, result_id, patch))


@router.delete("/results/{result_id}", status_code=204)
async def delete_result(auth: CurrentUser, result_id: UUID, db: DB) -> Response:
    await service.delete_result(db, auth.user.id, result_id)
    return Response(status_code=204)


@router.get("/courses/{course_id}/projection")
async def get_projection(
    auth: CurrentUser,
    course_id: UUID,
    db: DB,
    target: str | None = None,
    assume: Assumption = Assumption.current,
    assume_pct: Annotated[Decimal | None, Query(ge=0, le=100)] = None,
    component_id: UUID | None = None,
) -> ProjectionOut:
    """Grade projection with its formulas. `target` is a letter (the course's target letter by
    default); the per-component need is on `component_id`, else the final."""
    return await service.projection(
        db,
        auth.user.id,
        course_id,
        target=target,
        assume=assume,
        assume_pct=assume_pct,
        component_id=component_id,
    )
