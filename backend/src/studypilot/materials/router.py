"""Materials routes (API.md 4): materials, topic suggestions, topic coverage, search, topic
notes and drafts, and the course notes doc."""

from enum import StrEnum
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse
from starlette.datastructures import UploadFile

from studypilot.auth.deps import DB, CurrentUser
from studypilot.core import ratelimit
from studypilot.core.errors import FieldError, NotFound, ValidationFailed
from studypilot.core.uploads import capped_request
from studypilot.materials import notes, service
from studypilot.materials.ai_schemas import NoteAsk
from studypilot.materials.models import AssignmentStatus, MaterialKind
from studypilot.materials.schemas import (
    CourseNotesIn,
    CourseNotesOut,
    CourseNotesSaved,
    MaterialOut,
    MaterialPatch,
    NoteOut,
    NotesRequest,
    NoteWithCitationsOut,
    SearchHit,
    TopicCoverageOut,
    TopicNotesOut,
    TopicSuggestionsOut,
)
from studypilot.materials.uploads import MATERIAL_MAX_BYTES
from studypilot.storage.http import stream_object

router = APIRouter(tags=["materials"])
UPLOAD_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "properties": {
                        "file": {"type": "string", "format": "binary"},
                        "kind": {"type": "string", "enum": list(MaterialKind)},
                        "assignment_status": {"type": "string", "enum": list(AssignmentStatus)},
                        "title": {"type": "string", "maxLength": 200},
                    },
                    "required": ["file", "kind"],
                }
            }
        },
    }
}


def _invalid(field: str, message: str) -> ValidationFailed:
    return ValidationFailed(errors=[FieldError(field=field, message=message)])


def _choice[E: StrEnum](value: object, field: str, allowed: type[E]) -> E | None:
    """A form string as one of `allowed`, or None when it is absent; 422 otherwise."""
    if value is None or value == "":
        return None
    try:
        return allowed(str(value))
    except ValueError:
        raise _invalid(field, f"must be one of {', '.join(allowed)}") from None


@router.post("/courses/{course_id}/materials", status_code=202, openapi_extra=UPLOAD_BODY)
async def upload_material(
    request: Request, auth: CurrentUser, course_id: UUID, db: DB
) -> MaterialOut:
    """A PDF, PPTX, DOCX, Markdown, text or code file, up to 50 MB and 400 pages. Ingestion runs
    in the background."""
    ratelimit.hit(ratelimit.AI, "ai", str(auth.user.id))  # ingestion may call a vision model
    limit = MATERIAL_MAX_BYTES + 64 * 1024  # the file plus multipart overhead
    capped = capped_request(request, limit, "Materials can be up to 50 MB.")
    async with capped.form(max_files=1, max_fields=3) as form:
        file, title = form.get("file"), form.get("title")
        kind = _choice(form.get("kind"), "kind", MaterialKind)
        status = _choice(form.get("assignment_status"), "assignment_status", AssignmentStatus)
        if not isinstance(file, UploadFile):
            raise _invalid("file", "is required")
        if kind is None:
            raise _invalid("kind", "is required")
        title = title.strip() if isinstance(title, str) else ""
        if len(title) > 200:
            raise _invalid("title", "at most 200 characters")
        data, filename = await file.read(), file.filename
    row = await service.upload_material(
        db, auth.user.id, course_id, kind, status, title or None, data, filename
    )
    return MaterialOut.model_validate(row)


@router.get("/courses/{course_id}/materials")
async def list_materials(auth: CurrentUser, course_id: UUID, db: DB) -> list[MaterialOut]:
    """Newest first; archived materials are left out."""
    async with db.begin():
        rows = await service.list_materials(db, auth.user.id, course_id)
        return [MaterialOut.model_validate(r) for r in rows]


@router.get("/materials/{material_id}")
async def get_material(auth: CurrentUser, material_id: UUID, db: DB) -> MaterialOut:
    async with db.begin():
        return MaterialOut.model_validate(await service.get_material(db, auth.user.id, material_id))


@router.patch("/materials/{material_id}")
async def update_material(
    auth: CurrentUser, material_id: UUID, patch: MaterialPatch, db: DB
) -> MaterialOut:
    """Kind, assignment status (`submitted` emits AssignmentSubmitted) and title."""
    row = await service.update_material(db, auth.user.id, material_id, patch)
    return MaterialOut.model_validate(row)


@router.delete("/materials/{material_id}", status_code=204)
async def archive_material(auth: CurrentUser, material_id: UUID, db: DB) -> Response:
    """Archives: the material leaves lists, and its file and chunks stay for citations."""
    await service.archive_material(db, auth.user.id, material_id)
    return Response(status_code=204)


@router.post("/materials/{material_id}/retry", status_code=202)
async def retry_material(auth: CurrentUser, material_id: UUID, db: DB) -> MaterialOut:
    """Ingest a failed material again. 409 unless it failed."""
    ratelimit.hit(ratelimit.AI, "ai", str(auth.user.id))
    return MaterialOut.model_validate(await service.retry_material(db, auth.user.id, material_id))


@router.get("/materials/{material_id}/file", response_class=StreamingResponse)
async def get_material_file(
    auth: CurrentUser,
    material_id: UUID,
    db: DB,
    page: Annotated[int | None, Query(ge=1)] = None,
) -> StreamingResponse:
    """The stored file, or with `page`, that page as a PNG: a PDF page is rendered the first time
    it is asked for."""
    async with db.begin():
        row = await service.get_material(db, auth.user.id, material_id)
    if page is None:
        return await stream_object(row.storage_key, row.mime)
    if row.page_count is None or page > row.page_count:
        raise NotFound("No such page.")
    return await stream_object(await service.page_image(row, page), "image/png")


@router.post("/courses/{course_id}/topics:suggest")
async def suggest_topics(auth: CurrentUser, course_id: UUID, db: DB) -> TopicSuggestionsOut:
    """Topics proposed from the headings of the course's indexed materials, for the user to
    review. Nothing is saved, and names the course has are left out. 409 before a material is
    indexed, 402 when the budget is spent, 503 when the model fails."""
    ratelimit.hit(ratelimit.AI, "ai", str(auth.user.id))
    return TopicSuggestionsOut(topics=await service.suggest_topics(db, auth.user.id, course_id))


@router.get("/courses/{course_id}/topic-coverage")
async def get_topic_coverage(auth: CurrentUser, course_id: UUID, db: DB) -> TopicCoverageOut:
    """How the chunks of the course's indexed materials are tagged: the counts, chunks per topic
    (a topic missing here has no material yet) and the first 100 untagged chunks."""
    async with db.begin():
        return await service.topic_coverage(db, auth.user.id, course_id)


@router.get("/courses/{course_id}/search")
async def search_course(
    auth: CurrentUser,
    course_id: UUID,
    db: DB,
    q: Annotated[str, Query(min_length=1, max_length=500, pattern=r"\S")],
) -> list[SearchHit]:
    """Hybrid retrieval over the course's indexed materials (ALGORITHMS.md 18): up to 8 chunks,
    best first, each with its material and page or slide for a citation."""
    async with db.begin():
        return await service.retrieve(db, auth.user.id, course_id, q)


@router.post("/topics/{topic_id}/notes:generate", status_code=202)
async def generate_notes(
    auth: CurrentUser, topic_id: UUID, db: DB, body: NotesRequest | None = None
) -> NoteOut:
    """Draft notes on a topic: from the passages of the course's materials tagged with it, then
    what the student gave (`instruction`, `selection`, `section`, `own_content`), then web
    search. 250 words or fewer, or with `detail: long` ("More detail") up to 600. Returns the
    request, `writing`; NotesGenerated or NotesFailed follows."""
    ratelimit.hit(ratelimit.AI, "ai", str(auth.user.id))
    body = body or NotesRequest()
    ask = NoteAsk.model_validate(body.model_dump(exclude={"detail"}))
    return notes.note_out(await notes.request_notes(db, auth.user.id, topic_id, body.detail, ask))


@router.get("/topics/{topic_id}/notes")
async def get_topic_notes(auth: CurrentUser, topic_id: UUID, db: DB) -> TopicNotesOut:
    """Per detail, the newest request (writing, ready or failed) and the newest ready note, with
    the passages they cite."""
    async with db.begin():
        return await notes.topic_notes(db, auth.user.id, topic_id)


@router.get("/notes/{note_id}")
async def get_note(auth: CurrentUser, note_id: UUID, db: DB) -> NoteWithCitationsOut:
    """A draft (`writing`, `ready` or `failed` with `error_code`) with the passages it cites."""
    async with db.begin():
        return await notes.get_note(db, auth.user.id, note_id)


@router.get("/courses/{course_id}/notes")
async def get_course_notes(auth: CurrentUser, course_id: UUID, db: DB) -> CourseNotesOut:
    """The course's notes doc with the passages its chips cite. Before the first save, `doc` is
    null, `version` 0, and `seed` has each topic with its newest ready topic note."""
    return await notes.course_notes(db, auth.user.id, course_id)


@router.put("/courses/{course_id}/notes")
async def put_course_notes(
    auth: CurrentUser, course_id: UUID, db: DB, body: CourseNotesIn
) -> CourseNotesSaved:
    """Save the whole doc. `version` is the one the edits started from (0 for a new doc); 409
    `version_conflict` when the doc has changed since. 422 for a doc over 2 MB."""
    return await notes.save_course_notes(db, auth.user.id, course_id, body)
