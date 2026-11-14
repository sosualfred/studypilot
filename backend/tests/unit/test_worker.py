"""Worker shutdown: graceful with a deadline, immediate on a second signal."""

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from studypilot.worker import __main__ as worker


def test_the_first_signal_stops_with_a_deadline_and_the_second_exits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exits: list[int] = []
    timers: list[tuple[Any, ...]] = []
    monkeypatch.setattr(worker.os, "_exit", exits.append)
    monkeypatch.setattr(
        worker.threading,
        "Timer",
        lambda *args, **kwargs: timers.append(args) or SimpleNamespace(start=lambda: None),
    )
    stop = asyncio.Event()
    worker.on_stop_signal(stop)
    assert stop.is_set()
    assert exits == []
    assert timers[0][0] == worker.SHUTDOWN_GRACE_SECONDS < 10
    worker.on_stop_signal(stop)
    assert exits == [1]


def test_replay_needs_a_known_projection_and_a_user_id(capsys: pytest.CaptureFixture[str]) -> None:
    from studypilot.core.ids import new_id
    from studypilot.worker import replay

    assert replay.main(["projection=mastery", f"user={new_id()}"]) == 2  # not built yet (M-13)
    assert replay.main(["projection=fsrs", "user=me"]) == 2
    assert replay.main([]) == 2
    assert "usage: just replay projection={fsrs} user=<user id>" in capsys.readouterr().err
