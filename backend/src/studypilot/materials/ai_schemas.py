"""Materials LLM output schemas (AI.md 6, 7.3 and 7.4)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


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
        default=[], description="The course passages it draws on, by number: 3 for [C3]."
    )
    links: list[str] = Field(
        default=[],
        description="The web pages it draws on: URLs exactly as your web searches or fetches "
        "returned them.",
    )
    from_student: bool = Field(
        default=False, description="True when it draws on the student's own notes or content."
    )


class NoteDraft(BaseModel):
    """note_writer's output. Code checks it into a NoteBody."""

    paragraphs: list[NoteParagraph]


class WebLink(BaseModel):
    url: str
    title: str


class CheckedParagraph(BaseModel):
    """At least one source: passages, web pages the run read, or the student's own content."""

    text_md: str
    chunk_ids: list[UUID]  # the passages it cites
    links: list[WebLink] = []  # M-25: pages the run searched or fetched
    from_student: bool = False  # M-25: it draws on the student's notes or content


class NoteBody(BaseModel):
    """A note as stored (`notes.body`): the paragraphs that passed the citation check."""

    paragraphs: list[CheckedParagraph]


class NoteAsk(BaseModel):
    """What the student gave a draft from the notes doc (M-25), stored with the request
    (`notes.ask`) so the workflow builds its prompt from the row."""

    instruction: str | None = Field(default=None, max_length=1000)  # "explain currying"
    selection: str | None = Field(default=None, max_length=20_000)  # text they selected
    section: str | None = Field(default=None, max_length=20_000)  # the topic's section so far
    own_content: str | None = Field(default=None, max_length=20_000)  # pasted text or links

    @field_validator("*", mode="before")
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        return (value.strip() or None) if isinstance(value, str) else value
