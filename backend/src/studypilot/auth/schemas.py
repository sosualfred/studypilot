"""Auth and settings value objects and API models."""

from pydantic import BaseModel, Field

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class QuietHours(BaseModel):
    start: str = Field(default="23:00", pattern=HHMM)
    end: str = Field(default="07:00", pattern=HHMM)


class StyleSettings(BaseModel):
    concise: bool = True
    avoid_em_dashes: bool = True
