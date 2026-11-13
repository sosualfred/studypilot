"""Courses (API.md 3.3), grading schemes, results and projections (API.md 4.1), topics."""

from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from starlette.datastructures import UploadFile

from studypilot.auth.deps import DB, CurrentUser
from studypilot.core.errors import FieldError, ValidationFailed
from studypilot.core.uploads import capped_request
from studypilot.courses import outlines, service
from studypilot.courses.models import GradeComponent
from studypilot.courses.schemas import (
    Assumption,
    ComponentOut,
    CourseIn,
    CourseOut,
    CoursePatch,
    GradingSchemeIn,
    GradingSchemeOut,
    OutlineConfirmIn,
    OutlineOut,
    ProjectionOut,
    ResultIn,
    ResultOut,
    ResultPatch,
    TopicOut,
    TopicPatch,
    TopicsIn,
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


@router.get("/courses/{course_id}/topics")
async def list_topics(auth: CurrentUser, course_id: UUID, db: DB) -> list[TopicOut]:
    """The topic map: by week, then in the order the topics were added."""
    async with db.begin():
        return await service.list_topics(db, auth.user.id, course_id)


@router.post("/courses/{course_id}/topics", status_code=201)
async def create_topics(
    auth: CurrentUser, course_id: UUID, data: TopicsIn, db: DB
) -> list[TopicOut]:
    """Add topics (TopicsUpdated). The course's chunks are then tagged with them in the
    background. 422 for a name the course has or the request repeats, ignoring case."""
    return await service.add_topics(db, auth.user.id, course_id, data)


@router.patch("/topics/{topic_id}")
async def update_topic(auth: CurrentUser, topic_id: UUID, patch: TopicPatch, db: DB) -> TopicOut:
    """A rename emits TopicsUpdated. `objectives` replaces the list."""
    return await service.update_topic(db, auth.user.id, topic_id, patch)


@router.delete("/topics/{topic_id}", status_code=204)
async def delete_topic(auth: CurrentUser, topic_id: UUID, db: DB) -> Response:
    """Deletes the topic, its objectives and its chunk tags (TopicsUpdated)."""
    await service.delete_topic(db, auth.user.id, topic_id)
    return Response(status_code=204)


OUTLINE_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "properties": {"file": {"type": "string", "format": "binary"}},
                    "required": ["file"],
                }
            }
        },
    }
}


@router.post("/courses/{course_id}/outline", status_code=202, openapi_extra=OUTLINE_BODY)
async def upload_outline(
    request: Request, auth: CurrentUser, course_id: UUID, db: DB
) -> OutlineOut:
    """A PDF outline. Extraction runs in the background; GET the outline to review it."""
    limit = outlines.OUTLINE_MAX_BYTES + 64 * 1024  # the file plus multipart overhead
    capped = capped_request(request, limit, "Outlines can be up to 10 MB.")
    async with capped.form(max_files=1, max_fields=1) as form:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise ValidationFailed(errors=[FieldError(field="file", message="is required")])
        data, filename = await file.read(), file.filename
    row = await outlines.submit_outline(db, auth.user.id, course_id, data, filename)
    async with db.begin():
        return await outlines.outline_out(db, row)


@router.get("/outline-extractions/{outline_id}")
async def get_outline(auth: CurrentUser, outline_id: UUID, db: DB) -> OutlineOut:
    """Status, and once extracted, the review: components, dated events in UTC, topics, policy,
    cutoffs, aids and warnings."""
    async with db.begin():
        return await outlines.outline_out(
            db, await outlines.get_outline(db, auth.user.id, outline_id)
        )


@router.post("/outline-extractions/{outline_id}/confirm")
async def confirm_outline(
    auth: CurrentUser, outline_id: UUID, data: OutlineConfirmIn, db: DB
) -> OutlineOut:
    """Save the reviewed outline: the grading scheme (weights must add up to 100), new topics,
    the course's AI policy, cutoffs and aids, and the dated events as confirmed deadlines.
    Nothing is saved before this call. 409 unless the outline is extracted."""
    row = await outlines.confirm_outline(db, auth.user.id, outline_id, data)
    async with db.begin():
        return await outlines.outline_out(db, row)
