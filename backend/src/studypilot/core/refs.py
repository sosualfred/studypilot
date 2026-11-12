"""Shared value objects."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class SourceRef(BaseModel):
    """Where a piece of extracted or generated content came from."""

    kind: Literal["image", "pdf", "text", "dom", "ics", "chunk", "url", "manual"]
    capture_id: UUID | None = None
    chunk_id: UUID | None = None
    page: int | None = None  # 1-based
    bbox: tuple[float, float, float, float] | None = None  # x0, y0, x1, y1 normalized 0..1
    text_span: tuple[int, int] | None = None  # offsets into capture text
    selector: str | None = None
    url: str | None = None
    ics_uid: str | None = None
    quote: str | None = Field(default=None, max_length=300)
