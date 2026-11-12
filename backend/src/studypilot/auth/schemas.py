"""Auth and settings value objects and API models."""

from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

from studypilot.calendar.schemas import CalendarStatus

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class QuietHours(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    start: str = Field(default="23:00", pattern=HHMM)
    end: str = Field(default="07:00", pattern=HHMM)


class StyleSettings(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    concise: bool = True
    avoid_em_dashes: bool = True


class UserOut(BaseModel):
    id: UUID
    email: str
    display_name: str | None
    timezone: str


class Features(BaseModel):
    multi_user: bool


class MeOut(BaseModel):
    user: UserOut
    calendar: CalendarStatus
    csrf_token: str
    features: Features


class CsrfOut(BaseModel):
    csrf_token: str


class SettingsOut(BaseModel):
    timezone: str
    quiet_hours: QuietHours
    max_daily_minutes: int
    session_minutes: int
    reminder_minutes: int
    style: StyleSettings
    desired_retention: Decimal


class SettingsPatch(BaseModel):
    """Omitted fields stay as they are."""

    model_config = ConfigDict(extra="forbid")

    timezone: str | None = None
    quiet_hours: QuietHours | None = None
    max_daily_minutes: int | None = Field(None, ge=25, le=720)
    session_minutes: int | None = Field(None, ge=25, le=50)
    reminder_minutes: int | None = Field(None, ge=0, le=120)
    style: StyleSettings | None = None
    desired_retention: Decimal | None = Field(None, ge=Decimal("0.70"), le=Decimal("0.97"))

    @field_validator("timezone")
    @classmethod
    def _known_zone(cls, v: str | None) -> str | None:
        if v is not None:
            try:
                ZoneInfo(v)
            except (ZoneInfoNotFoundError, ValueError):
                raise ValueError("unknown IANA timezone") from None
        return v
