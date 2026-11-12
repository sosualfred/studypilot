"""Materials LLM output schemas (AI.md 7.3)."""

from pydantic import BaseModel, Field


class PageTranscription(BaseModel):
    markdown: str = Field(
        description="The page as Markdown, math as LaTeX between $ (inline) or $$ (display)."
    )
