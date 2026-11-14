"""Worker shutdown: graceful with a deadline, immediate on a second signal."""

import asyncio
import subprocess
import sys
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


def test_the_worker_registers_every_modules_consumers() -> None:
    """The worker imports each consumers module for its side effect, so a lint fix that drops
    those imports would silently stop every reaction. A fresh interpreter, so modules other tests
    imported cannot hide it."""
    expected = {
        "CalendarConnected": "calendar.ensure_study_calendar",
        "CaptureReceived": "capture.extract_deadlines",
        "OutlineSubmitted": "courses.extract_outline",
        "CardsRequested": "learning.generate_cards",
        "MaterialUploaded": "materials.ingest",
        "QuestionRequested": "practice.generate_question",
    }
    check = (
        "import studypilot.worker.__main__\n"
        "from studypilot.events.consumers import subscribers\n"
        f"expected = {expected!r}\n"
        "missing = [n for t, n in expected.items() if n not in {c.name for c in subscribers(t)}]\n"
        "assert not missing, missing\n"
    )
    done = subprocess.run([sys.executable, "-c", check], capture_output=True, text=True)  # noqa: S603
    assert done.returncode == 0, done.stderr[-2000:]
