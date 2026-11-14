"""Events: transactional outbox, registry and consumers (EVENTS.md).

Domain modules import from here, not from the submodules: import-linter forbids importing
another package's `consumers` module, and `studypilot.events.consumers` matches that rule.
"""

from studypilot.events.consumers import consumer, load_event
from studypilot.events.envelope import Actor, EventEnvelope
from studypilot.events.outbox import emit, new_event
from studypilot.events.registry import event_payload, upcaster
from studypilot.events.replay import history

__all__ = [
    "Actor",
    "EventEnvelope",
    "consumer",
    "emit",
    "event_payload",
    "history",
    "load_event",
    "new_event",
    "upcaster",
]
