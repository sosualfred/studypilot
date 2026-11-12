"""Object storage port (INTEGRATIONS.md 9). Keys: `u/{user_id}/{kind}/{id}/{uuid}.{ext}`.

Objects are private: they reach the browser only through API streaming endpoints.
"""

import re
from collections.abc import AsyncIterator
from functools import lru_cache
from pathlib import Path
from typing import Protocol
from uuid import UUID

from studypilot.core.config import get_settings
from studypilot.core.ids import new_id

CHUNK_SIZE = 64 * 1024
_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*")


class ObjectNotFound(LookupError):
    pass


def check_key(key: str) -> str:
    """A relative `/`-separated key. Every segment starts with a letter or digit, so there are
    no empty, `.` or `..` segments."""
    if not _KEY.fullmatch(key):
        raise ValueError(f"invalid storage key {key!r}")
    return key


def check_prefix(prefix: str) -> str:
    """A non-empty folder prefix ending in `/`, so `u/1/` never matches `u/10/`."""
    if not prefix.endswith("/"):
        raise ValueError(f"storage prefix must end with '/': {prefix!r}")
    check_key(prefix[:-1])
    return prefix


def object_key(user_id: UUID, kind: str, owner_id: UUID, ext: str) -> str:
    return check_key(f"u/{user_id}/{kind}/{owner_id}/{new_id()}.{ext.lower()}")


def user_prefix(user_id: UUID) -> str:
    return f"u/{user_id}/"


class Storage(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None: ...

    def get_stream(self, key: str) -> AsyncIterator[bytes]:
        """Chunks of the object; raises ObjectNotFound on the first read if it is missing."""
        ...

    async def exists(self, key: str) -> bool: ...

    async def delete_prefix(self, prefix: str) -> int:
        """Delete every object under `prefix`; returns how many."""
        ...


@lru_cache
def get_storage() -> Storage:
    """S3 (R2 in prod, MinIO in dev) when SP_S3_ENDPOINT_URL is set, else the local disk."""
    # Imported here: the adapters import this module.
    from studypilot.storage.local import LocalStorage
    from studypilot.storage.s3 import S3Storage

    settings = get_settings()
    if settings.s3_endpoint_url:
        return S3Storage.from_settings(settings)
    if settings.env == "prod":  # a container disk would lose every upload on redeploy
        raise RuntimeError("SP_S3_ENDPOINT_URL is required in prod")
    return LocalStorage(Path(".data/storage"))
