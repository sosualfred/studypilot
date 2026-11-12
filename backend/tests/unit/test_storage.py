"""Adapter selection (INTEGRATIONS.md 9)."""

from collections.abc import Iterator

import pytest

from studypilot.core import config
from studypilot.storage import base
from studypilot.storage.local import LocalStorage


@pytest.fixture(autouse=True)
def fresh_caches() -> Iterator[None]:
    config.get_settings.cache_clear()
    base.get_storage.cache_clear()
    yield
    config.get_settings.cache_clear()
    base.get_storage.cache_clear()


def test_without_an_endpoint_dev_uses_the_local_disk() -> None:
    assert isinstance(base.get_storage(), LocalStorage)


def test_prod_refuses_the_local_disk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SP_ENV", "prod")
    with pytest.raises(RuntimeError, match="SP_S3_ENDPOINT_URL"):
        base.get_storage()
