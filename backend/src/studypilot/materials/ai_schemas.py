"""Materials LLM output schemas (AI.md 6, 7.3 and 7.4)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class PageTranscription(BaseModel):
    markdown: str = Field(
        description="The page as Markdown, math as LaTeX between $ (inline) or $$ (display)."
    )


class TopicFit(BaseModel):
    topic: str = Field(description="A topic key from the list, such as T3.")
    fit: Literal["main", "partial"] = Field(
        description="main: the chunk is mostly about the topic. partial: it covers part of it, "
        "or introduces or sums it up."
    )


class ChunkTags(BaseModel):
    chunk: int = Field(description="The chunk's number, such as 4 for [C4].")
    topics: list[TopicFit] = Field(
        default=[], description="Best fit first, at most 3. Empty when no topic fits."
    )


class ChunkTagBatch(BaseModel):
    chunks: list[ChunkTags]


class ProposedTopic(BaseModel):
    """A suggestion the user reviews; the same shape as a topic they create."""

    name: str = Field(max_length=200)
    week: int | None = Field(default=None, ge=1, le=30)
    description: str | None = Field(default=None, max_length=1000)
    objectives: list[str] = []


class TopicProposal(BaseModel):
    topics: list[ProposedTopic]


class NoteParagraph(BaseModel):
    text_md: str = Field(
        description="One paragraph of Markdown, math as LaTeX between $ (inline) or $$ (display)."
    )
    sources: list[int] = Field(
        default=[],
        description="The passages it draws on, at least one, by number: 3 for [C3].",
    )


class NoteDraft(BaseModel):
    """note_writer's output. Code checks it into a NoteBody."""

    paragraphs: list[NoteParagraph]


class CheckedParagraph(BaseModel):
    text_md: str
    chunk_ids: list[UUID]  # the passages it cites, never empty


class NoteBody(BaseModel):
    """A note as stored (`notes.body`): the paragraphs that passed the citation check."""

    paragraphs: list[CheckedParagraph]
