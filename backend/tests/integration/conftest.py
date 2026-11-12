"""Integration fixtures: one pgvector Postgres container per session, migrated to head."""

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from dbos import DBOS
from sqlalchemy.engine import make_url
from testcontainers.community.postgres import PostgresContainer

import studypilot.models  # noqa: F401  # FK targets must be on Base.metadata before any flush
from studypilot.core import config, db
from studypilot.events.consumers import register_queues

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
