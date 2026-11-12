"""Storage contract: the same tests against the local adapter and MinIO (P0-07)."""

import os
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr
from testcontainers.core.container import DockerContainer

from studypilot.core.config import Settings
from studypilot.core.ids import new_id
from studypilot.storage.base import ObjectNotFound, Storage, object_key, user_prefix
from studypilot.storage.local import LocalStorage
from studypilot.storage.s3 import S3Storage

# Same image as infra/compose.dev.yml.
MINIO_IMAGE = (
    "cgr.dev/chainguard/minio"
    "@sha256:db3f583fa49121942168bd6383a773b2cde3384c9a99bf7193560b9a0f3a28fd"
)


@pytest.fixture(scope="session")
def minio() -> Iterator[S3Storage]:
    container = (
        DockerContainer(MINIO_IMAGE)
        .with_command("server /data")
        .with_env("MINIO_ROOT_USER", "sp-test")
        .with_env("MINIO_ROOT_PASSWORD", "sp-test-password")
        .with_exposed_ports(9000)
    )
    with container:
        url = f"http://{container.get_container_host_ip()}:{container.get_exposed_port(9000)}"
        deadline = time.monotonic() + 60
        while True:
            try:
                if httpx.get(f"{url}/minio/health/live", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            assert time.monotonic() < deadline, "MinIO did not start"
            time.sleep(0.2)
        settings = Settings.model_construct(
            s3_endpoint_url=url,
            s3_bucket="contract",
            s3_access_key_id=SecretStr("sp-test"),
            s3_secret_access_key=SecretStr("sp-test-password"),
            s3_region="us-east-1",
        )
        storage = S3Storage.from_settings(settings)
        storage.client.create_bucket(Bucket="contract")
        yield storage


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
