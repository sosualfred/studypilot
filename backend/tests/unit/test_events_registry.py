"""Event registry, upcasters and emit-time checks. Validation runs before the session is used."""

from typing import Any
from unittest.mock import AsyncMock

import pytest
from pydantic import BaseModel, Field

import studypilot.worker.__main__  # noqa: F401  # pyright: ignore[reportUnusedImport]  # registers all events
from studypilot.core.ids import new_id
from studypilot.events import consumers, outbox
from studypilot.events.registry import (
    EventError,
    InvalidEventPayload,
    Registry,
    UnknownEventType,
    registry,
)


class GreetedV1(BaseModel):
    name: str


class Greeted(BaseModel):
    first: str
    last: str
    count: int = Field(ge=0)


class Waved(BaseModel):
    times: int


@pytest.fixture
def reg(monkeypatch: pytest.MonkeyPatch) -> Registry:
    reg = Registry()
    reg.event_payload("Greeted", aggregate="test", version=1)(GreetedV1)
    reg.event_payload("Greeted", aggregate="test", version=2)(Greeted)
    reg.event_payload("Waved", aggregate="test")(Waved)
    monkeypatch.setattr(outbox, "registry", reg)
    monkeypatch.setattr(consumers, "registry", reg)
    return reg


def event(payload: BaseModel) -> Any:
    return outbox.new_event(payload, aggregate_id=new_id(), user_id=None)


def test_every_old_version_has_an_upcaster() -> None:
    assert registry.missing_upcasters() == []


async def test_emit_rejects_unknown_types(reg: Registry) -> None:
    class Unregistered(BaseModel):
        pass

    with pytest.raises(UnknownEventType, match="Unregistered is not a registered event payload"):
        event(Unregistered())
    with pytest.raises(UnknownEventType, match="'Nope'"):
        await outbox.emit(AsyncMock(), event(Waved(times=1)).model_copy(update={"type": "Nope"}))


async def test_emit_rejects_invalid_payloads(reg: Registry) -> None:
    invalid = Greeted.model_construct(first="Ada", last="Lovelace", count=-1)
    with pytest.raises(InvalidEventPayload, match="count"):
        await outbox.emit(AsyncMock(), event(invalid))
    with pytest.raises(InvalidEventPayload, match="emits as v2, not v1"):
        await outbox.emit(AsyncMock(), event(GreetedV1(name="Ada Lovelace")))
    wrong_model = event(Waved(times=1)).model_copy(update={"type": "Greeted", "schema_version": 2})
    with pytest.raises(InvalidEventPayload, match="needs a Greeted payload, got Waved"):
        await outbox.emit(AsyncMock(), wrong_model)


def test_load_upcasts_to_the_latest_version(reg: Registry) -> None:
    with pytest.raises(EventError, match="missing upcaster Greeted v1 -> v2"):
        reg.load("Greeted", 1, {"name": "Ada Lovelace"})
    assert reg.missing_upcasters() == ["Greeted v1 -> v2"]

    @reg.upcaster("Greeted", from_version=1)
    def _(payload: dict[str, Any]) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        first, last = payload["name"].split(" ", 1)
        return {"first": first, "last": last, "count": 0}

    assert reg.missing_upcasters() == []
    assert reg.load("Greeted", 1, {"name": "Ada Lovelace"}) == (
        2,
        Greeted(first="Ada", last="Lovelace", count=0),
    )
    with pytest.raises(ValueError, match="already registered"):
        reg.event_payload("Waved", aggregate="test")(Waved)


def test_correlation_comes_from_the_cause_then_the_request(reg: Registry) -> None:
    first = event(Waved(times=1))
    request_id = new_id()
    token = outbox.correlation_id.set(request_id)
    try:
        in_request = event(Waved(times=2))
        follow_up = outbox.new_event(
            Waved(times=3), aggregate_id=new_id(), user_id=None, causation=first
        )
    finally:
        outbox.correlation_id.reset(token)
    assert first.causation_id is None
    assert in_request.correlation_id == request_id
    assert (follow_up.causation_id, follow_up.correlation_id) == (
        first.event_id,
        first.correlation_id,
    )


def test_consumer_registration_is_checked(reg: Registry) -> None:
    async def handler(event_id: str) -> None: ...

    with pytest.raises(ValueError, match="unknown event type 'Nope'"):
        consumers.consumer("Nope", name="t.nope")(handler)
    with pytest.raises(ValueError, match="unknown queue 'nope'"):
        consumers.consumer("Waved", name="t.queue", queue="nope")(handler)
    with pytest.raises(ValueError, match="partitioned"):
        consumers.consumer("Waved", name="t.ordered", ordered=True)(handler)
    with pytest.raises(ValueError, match="partitioned"):
        consumers.consumer("Waved", name="t.unordered", queue="projections")(handler)
