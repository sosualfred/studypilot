"""Event payloads: (type, version) -> model, plus upcasters (EVENTS.md 7).

Register a payload with `@event_payload("DeadlineConfirmed", aggregate="academic_event")`.
To change it, register version N+1 and an `@upcaster("DeadlineConfirmed", from_version=N)`.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

type Upcaster = Callable[[dict[str, Any]], dict[str, Any]]


class EventError(Exception):
    """A programming error in emitting or loading an event."""


class UnknownEventType(EventError):
    pass


class InvalidEventPayload(EventError):
    pass


@dataclass(frozen=True)
class PayloadSpec:
    event_type: str
    version: int
    aggregate_type: str
    model: type[BaseModel]


class Registry:
    def __init__(self) -> None:
        self._by_key: dict[tuple[str, int], PayloadSpec] = {}
        self._by_model: dict[type[BaseModel], PayloadSpec] = {}
        self._latest: dict[str, int] = {}
        self._upcasters: dict[tuple[str, int], Upcaster] = {}

    def event_payload[M: type[BaseModel]](
        self, event_type: str, *, aggregate: str, version: int = 1
    ) -> Callable[[M], M]:
        def register(model: M) -> M:
            if (event_type, version) in self._by_key:
                raise ValueError(f"{event_type} v{version} is already registered")
            spec = PayloadSpec(event_type, version, aggregate, model)
            self._by_key[(event_type, version)] = spec
            self._by_model[model] = spec
            self._latest[event_type] = max(version, self._latest.get(event_type, 0))
            return model

        return register

    def upcaster(self, event_type: str, *, from_version: int) -> Callable[[Upcaster], Upcaster]:
        def register(fn: Upcaster) -> Upcaster:
            self._upcasters[(event_type, from_version)] = fn
            return fn

        return register

    def is_known(self, event_type: str) -> bool:
        return event_type in self._latest

    def spec_for(self, model: type[BaseModel]) -> PayloadSpec:
        try:
            return self._by_model[model]
        except KeyError:
            raise UnknownEventType(
                f"{model.__name__} is not a registered event payload; add @event_payload(...)"
            ) from None

    def _latest_spec(self, event_type: str) -> PayloadSpec:
        if event_type not in self._latest:
            raise UnknownEventType(
                f"unknown event type {event_type!r}; register its payload with @event_payload"
            )
        return self._by_key[(event_type, self._latest[event_type])]

    def validate(self, event_type: str, version: int, payload: BaseModel) -> dict[str, Any]:
        """Check a payload before emit and return its JSON form. Only the latest version emits."""
        spec = self._latest_spec(event_type)
        if version != spec.version:
            raise InvalidEventPayload(f"{event_type} emits as v{spec.version}, not v{version}")
        if not isinstance(payload, spec.model):
            raise InvalidEventPayload(
                f"{event_type} needs a {spec.model.__name__} payload, got {type(payload).__name__}"
            )
        try:  # instances can be invalid (model_construct, mutation), so validate the dump again
            return spec.model.model_validate(payload.model_dump(mode="json")).model_dump(
                mode="json"
            )
        except ValidationError as e:
            raise InvalidEventPayload(f"invalid {event_type} v{version} payload: {e}") from e

    def load(self, event_type: str, version: int, payload: dict[str, Any]) -> tuple[int, BaseModel]:
        """Upcast a stored payload to the latest version and validate it."""
        spec = self._latest_spec(event_type)
        for v in range(version, spec.version):
            upcast = self._upcasters.get((event_type, v))
            if upcast is None:
                raise EventError(f"missing upcaster {event_type} v{v} -> v{v + 1}")
            payload = upcast(payload)
        return spec.version, spec.model.model_validate(payload)

    def missing_upcasters(self) -> list[str]:
        return [
            f"{t} v{v} -> v{v + 1}"
            for t, latest in self._latest.items()
            for v in range(1, latest)
            if (t, v) not in self._upcasters
        ]


registry = Registry()
event_payload = registry.event_payload
upcaster = registry.upcaster
