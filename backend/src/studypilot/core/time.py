"""UTC helpers. Times are stored as UTC plus an IANA zone where wall-clock time matters."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo


def utc_now() -> datetime:
    return datetime.now(UTC)


def local_to_utc(local: datetime, tz: str) -> tuple[datetime, bool]:
    """Convert a naive local wall time to aware UTC.

    Ambiguous times (fall back) take the first occurrence (fold=0). Nonexistent times (spring
    forward gap) shift forward by the gap; the second value flags that shift.
    """
    zone = ZoneInfo(tz)
    utc = local.replace(tzinfo=zone, fold=0).astimezone(UTC)
    shifted = utc.astimezone(zone).replace(tzinfo=None) != local.replace(tzinfo=None)
    return utc, shifted
