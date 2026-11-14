"""Hermetic test settings: `just test` loads the dev .env, which must never reach tests."""

import base64
import os

import pytest

from studypilot.core import ratelimit  # reads no settings

os.environ.update(
    {
        "SP_ENV": "test",
        # Closed port: unit tests never reach a database. Integration fixtures override these.
        "SP_DATABASE_URL": "postgresql+asyncpg://sp:sp@127.0.0.1:1/unused",
        "SP_DBOS_SYSTEM_DATABASE_URL": "postgresql://sp:sp@127.0.0.1:1/unused",
        "SP_ENC_KEYS": f'{{"t1": "{base64.b64encode(bytes(32)).decode()}"}}',
        "SP_ENC_ACTIVE_KID": "t1",
    }
)
for _secret in (
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
    "YOUTUBE_API_KEY",
    "BRAVE_SEARCH_API_KEY",
    "GOOGLE_OAUTH_CLIENT_SECRET",
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_EXPORTER_OTLP_HEADERS",
    "SP_S3_ENDPOINT_URL",  # tests use the local adapter or their own MinIO, never the dev one
    "SP_S3_ACCESS_KEY_ID",
    "SP_S3_SECRET_ACCESS_KEY",
):
    os.environ.pop(_secret, None)


@pytest.fixture(autouse=True)
def fresh_rate_limits() -> None:
    """Limits live in process memory; every test starts with empty windows."""
    ratelimit.storage.reset()
