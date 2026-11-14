"""Integration fixtures: one pgvector Postgres container per session, migrated to head."""

import os
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from alembic import command
from alembic.config import Config
from dbos import DBOS
from joserfc.jwk import RSAKey
from pydantic import SecretStr
from pydantic_ai import Agent
from sqlalchemy.engine import make_url
from testcontainers.community.postgres import PostgresContainer
from testcontainers.core.container import DockerContainer

import studypilot.models  # FK targets must be on Base.metadata before any flush
import studypilot.worker.__main__  # noqa: F401  # every consumer the worker runs, before launch
from studypilot.auth import google
from studypilot.core import config, db
from studypilot.core.ids import new_id
from studypilot.events.consumers import register_queues
from studypilot.storage.s3 import S3Storage

from .google_fake import (
    BASE,
    CLIENT_ID,
    DISCOVERY,
    JWKS_URL,
    REVOKE_URL,
    TOKEN_URL,
    FakeGoogle,
    new_client,
)

# Same image as infra/compose.dev.yml.
PG_IMAGE = (
    "pgvector/pgvector:pg17-trixie"
    "@sha256:01215e09bd4bd582d20230e025b6c971deeeffee49ceef1aae167e839cb62a7e"
)
ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def migrate(url: str, revision: str = "head", *, down: bool = False) -> None:
    cfg = Config(str(ALEMBIC_INI))
    cfg.attributes.update(database_url=url, configure_logger=False)
    (command.downgrade if down else command.upgrade)(cfg, revision)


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
        settings = config.Settings.model_construct(
            s3_endpoint_url=url,
            s3_bucket="contract",
            s3_access_key_id=SecretStr("sp-test"),
            s3_secret_access_key=SecretStr("sp-test-password"),
            s3_region="us-east-1",
        )
        storage = S3Storage.from_settings(settings)
        storage.client.create_bucket(Bucket="contract")
        yield storage


@pytest.fixture(scope="session")
def postgres() -> Iterator[PostgresContainer]:
    with PostgresContainer(
        PG_IMAGE, username="sp", password="sp", dbname="studypilot", driver="asyncpg"
    ) as pg:
        yield pg


@pytest.fixture(scope="session")
def database_url(postgres: PostgresContainer) -> str:
    """A migrated database; app code (get_settings, get_engine) points at it from here on."""
    url = postgres.get_connection_url()
    migrate(url)
    os.environ["SP_DATABASE_URL"] = url
    for cached in (config.get_settings, db.get_engine, db.get_sessionmaker):
        cached.cache_clear()
    return url


@pytest.fixture(scope="session")
async def dbos_worker(database_url: str) -> AsyncIterator[None]:
    """DBOS launched on the test loop, as in the worker. Test modules register their workflows and
    consumers at import, which pytest finishes before any fixture runs."""
    system_db = make_url(database_url).set(drivername="postgresql", database="studypilot_dbos")
    DBOS(
        config={
            "name": "studypilot-test",
            "system_database_url": system_db.render_as_string(hide_password=False),
        }
    )
    DBOS.launch()  # creates the system database
    await register_queues()
    yield
    DBOS.destroy()


@pytest.fixture
def fake_google(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGoogle]:
    """Google's OAuth endpoints, mocked, for a fresh allowlisted account."""
    email, sub = f"{new_id().hex}@example.test", new_id().hex
    other = f"other-{new_id().hex}@example.test"  # a second allowed account, see sign_in_other
    monkeypatch.setenv("SP_BASE_URL", BASE)
    monkeypatch.setenv("SP_ALLOWED_GOOGLE_EMAILS", f"{other}, {email.upper()}")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(google, "_discovery", None)
    monkeypatch.setattr(google, "_keys", None)
    config.get_settings.cache_clear()
    key = RSAKey.generate_key(2048, parameters={"kid": "k1"})
    with respx.mock(assert_all_called=False) as mock:
        mock.get(google.DISCOVERY_URL).respond(json=DISCOVERY)
        mock.get(JWKS_URL).respond(json={"keys": [key.as_dict(private=False)]})
        yield FakeGoogle(
            mock, key, email, sub, mock.post(TOKEN_URL), mock.post(REVOKE_URL).respond(200), other
        )
    config.get_settings.cache_clear()


@pytest.fixture
async def client(fake_google: FakeGoogle) -> AsyncIterator[httpx.AsyncClient]:
    async with new_client() as c:
        yield c


@pytest.fixture(scope="session", autouse=True)
def no_real_models() -> Iterator[None]:
    """Any drain may run consumers for what other tests left. Their model boundaries answer
    "nothing found" here: no deadlines, no topic tags, no page transcript (Docling's text stays)
    and no flashcards. Tests that need outputs swap in their own fake."""
    from studypilot.capture import consumers
    from studypilot.capture.ai_schemas import DeadlineExtraction
    from studypilot.learning import consumers as learning
    from studypilot.materials import consumers as materials
    from studypilot.materials.ai_schemas import ChunkTagBatch

    async def nothing_found(*_: object, **__: object) -> DeadlineExtraction:
        return DeadlineExtraction(candidates=[], nothing_found_reason="Test run: no model.")

    async def no_tags(agent: Agent[Any, Any], *_: object, **__: object) -> ChunkTagBatch:
        if agent.name != "topic_tagger":
            raise RuntimeError("Test run: no model.")
        return ChunkTagBatch(chunks=[])

    async def no_model(*_: object, **__: object) -> None:
        raise RuntimeError("Test run: no model.")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(consumers, "run_structured", nothing_found)
        patch.setattr(materials, "run_structured", no_tags)
        patch.setattr(learning, "run_structured", no_model)
        yield
