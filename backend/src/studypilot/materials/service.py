"""Materials (API.md 4, INTEGRATIONS.md 6): upload, list, edit and archive. Ingestion is M-05."""

import asyncio
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.core.errors import Conflict, FieldError, NotFound, ValidationFailed
from studypilot.core.ids import new_id
from studypilot.core.time import utc_now
from studypilot.courses import service as courses
from studypilot.events import emit, new_event
from studypilot.materials.events import AssignmentSubmitted, MaterialUploaded
from studypilot.materials.models import AssignmentStatus, Material, MaterialKind, MaterialStatus
from studypilot.materials.schemas import MaterialPatch
from studypilot.materials.uploads import check_material
from studypilot.storage import base as storage


def page_key(user_id: UUID, material_id: UUID, page: int, ext: str) -> str:
    """Where ingestion stores a rendered page (M-05)."""
    return storage.check_key(f"u/{user_id}/material/{material_id}/pages/{page}.{ext}")


def _status(kind: MaterialKind, status: AssignmentStatus | None) -> AssignmentStatus | None:
    """An assignment always has a status, active by default; other kinds have none."""
    if kind == MaterialKind.assignment:
        return status or AssignmentStatus.active
    if status is not None:
        message = "only assignments have a status"
        raise ValidationFailed(errors=[FieldError(field="assignment_status", message=message)])
    return None


async def upload_material(
    db: AsyncSession,
    user_id: UUID,
    course_id: UUID,
    kind: MaterialKind,
    assignment_status: AssignmentStatus | None,
    title: str | None,
    data: bytes,
    filename: str | None,
) -> Material:
    """Check, store, insert and emit MaterialUploaded."""
    status = _status(kind, assignment_status)
    mime, ext, pages = await asyncio.to_thread(check_material, data, filename)
    async with db.begin():
        await courses.get_course(db, user_id, course_id)  # 404 before anything is stored
    material_id = new_id()
    key = storage.object_key(user_id, "material", material_id, ext)
    # ponytail: as for captures, a failed insert after this leaves an orphan object.
    await storage.get_storage().put(key, data, mime)
    async with db.begin():
        row = Material(
            id=material_id,
            user_id=user_id,
            course_id=course_id,
            kind=kind,
            assignment_status=status,
            title=title or Path(filename or "").stem[:200] or "Untitled",
            storage_key=key,
            mime=mime,
            size_bytes=len(data),
            page_count=pages,
            status=MaterialStatus.uploaded,
        )
        db.add(row)
        await db.flush()
        event = MaterialUploaded(material_id=row.id, course_id=course_id, kind=kind, mime=mime)
        await emit(db, new_event(event, aggregate_id=row.id, user_id=user_id))
    return row


async def list_materials(db: AsyncSession, user_id: UUID, course_id: UUID) -> list[Material]:
    """A course's materials, newest first; archived ones are left out."""
    await courses.get_course(db, user_id, course_id)
    return list(
        await db.scalars(
            select(Material)
            .where(
                Material.user_id == user_id,
                Material.course_id == course_id,
                Material.archived_at.is_(None),
            )
            .order_by(Material.created_at.desc(), Material.id.desc())
        )
    )


async def get_material(db: AsyncSession, user_id: UUID, material_id: UUID) -> Material:
    row = await db.scalar(
        select(Material).where(
            Material.id == material_id,
            Material.user_id == user_id,
            Material.archived_at.is_(None),
        )
    )
    if row is None:
        raise NotFound("Material not found.")
    return row


async def update_material(
    db: AsyncSession, user_id: UUID, material_id: UUID, patch: MaterialPatch
) -> Material:
    """Kind, assignment status and title. Marking an assignment submitted emits
    AssignmentSubmitted."""
    async with db.begin():
        row = await get_material(db, user_id, material_id)
        kind = patch.kind or row.kind
        keep = row.assignment_status if kind == MaterialKind.assignment else None
        status = _status(kind, patch.assignment_status or keep)
        submitted = (
            status == AssignmentStatus.submitted
            and row.assignment_status != AssignmentStatus.submitted
        )
        row.kind, row.assignment_status = kind, status
        if patch.title is not None:
            row.title = patch.title
        if submitted:
            event = AssignmentSubmitted(material_id=row.id, course_id=row.course_id)
            await emit(db, new_event(event, aggregate_id=row.id, user_id=user_id))
    return row


async def archive_material(db: AsyncSession, user_id: UUID, material_id: UUID) -> None:
    """Hidden from lists and retrieval; the file and any chunks stay, so citations resolve."""
    async with db.begin():
        row = await get_material(db, user_id, material_id)
        row.archived_at = utc_now()


async def retry_material(db: AsyncSession, user_id: UUID, material_id: UUID) -> Material:
    """Queue a failed material for ingestion again."""
    async with db.begin():
        row = await get_material(db, user_id, material_id)
        if row.status != MaterialStatus.failed:
            raise Conflict("Only a failed material can be retried.")
        row.status, row.error_code = MaterialStatus.uploaded, None
        event = MaterialUploaded(
            material_id=row.id, course_id=row.course_id, kind=row.kind, mime=row.mime
        )
        await emit(db, new_event(event, aggregate_id=row.id, user_id=user_id))
    return row
