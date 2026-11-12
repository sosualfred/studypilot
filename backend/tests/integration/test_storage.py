"""Storage contract: the same tests against the local adapter and MinIO (P0-07)."""

import os
from pathlib import Path

import pytest

from studypilot.core.ids import new_id
from studypilot.storage.base import ObjectNotFound, Storage, object_key, user_prefix
from studypilot.storage.local import LocalStorage


@pytest.fixture(params=["local", "s3"])
def storage(request: pytest.FixtureRequest, tmp_path: Path) -> Storage:
    if request.param == "local":
        return LocalStorage(tmp_path)
    return request.getfixturevalue("minio")


async def read(storage: Storage, key: str) -> bytes:
    return b"".join([chunk async for chunk in storage.get_stream(key)])


async def test_put_exists_and_stream_round_trip(storage: Storage) -> None:
    user = new_id()
    key = object_key(user, "capture", new_id(), "PDF")
    assert key.startswith(f"u/{user}/capture/")
    assert key.endswith(".pdf")
    data = os.urandom(200_000)  # several chunks
    assert not await storage.exists(key)
    await storage.put(key, data, "application/pdf")
    assert await storage.exists(key)
    assert await read(storage, key) == data


async def test_missing_objects_raise_object_not_found(storage: Storage) -> None:
    with pytest.raises(ObjectNotFound):
        await read(storage, object_key(new_id(), "capture", new_id(), "png"))


async def test_delete_prefix_stays_inside_the_folder(storage: Storage) -> None:
    user = new_id()
    keys = [object_key(user, kind, new_id(), "txt") for kind in ("capture", "capture", "material")]
    neighbour = f"u/{user}0/capture/{new_id()}/x.txt"  # same string prefix, another folder
    for key in [*keys, neighbour]:
        await storage.put(key, b"x", "text/plain")
    assert await storage.delete_prefix(user_prefix(user)) == 3
    assert [await storage.exists(key) for key in keys] == [False, False, False]
    assert await storage.exists(neighbour)
    assert await storage.delete_prefix(user_prefix(user)) == 0


@pytest.mark.parametrize(
    "key", ["", "/abs", "../etc/passwd", "u//x", "u/./x", "u/x/../../y", "u\\x", "u/x/"]
)
async def test_unsafe_keys_are_refused(storage: Storage, key: str) -> None:
    with pytest.raises(ValueError, match="invalid storage key"):
        await storage.put(key, b"x", "text/plain")


@pytest.mark.parametrize("prefix", ["", "/", "u", "u/1", "../"])
async def test_delete_prefix_needs_a_folder(storage: Storage, prefix: str) -> None:
    with pytest.raises(ValueError, match="storage"):
        await storage.delete_prefix(prefix)
