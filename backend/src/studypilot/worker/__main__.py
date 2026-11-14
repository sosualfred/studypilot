"""Worker entry point: `python -m studypilot.worker`."""

import asyncio
import os
import signal
import threading

import structlog
from dbos import DBOS, ScheduleInput

import studypilot.calendar.consumers  # pyright: ignore[reportUnusedImport]
import studypilot.capture.consumers  # pyright: ignore[reportUnusedImport]
import studypilot.courses.consumers  # pyright: ignore[reportUnusedImport]
import studypilot.learning.consumers  # pyright: ignore[reportUnusedImport]
import studypilot.materials.consumers  # pyright: ignore[reportUnusedImport]
import studypilot.models  # pyright: ignore[reportUnusedImport]  # full metadata
import studypilot.practice.consumers  # noqa: F401  # pyright: ignore[reportUnusedImport]
from studypilot.ai.telemetry import configure_tracing
from studypilot.auth.workflows import purge_expired
from studypilot.core.config import get_settings
from studypilot.core.logging import configure_logging
from studypilot.events.consumers import register_queues
from studypilot.events.dispatcher import run_dispatcher

# Import every module that defines consumers, workflows or durable agents above this line,
# before DBOS.launch().

# Pinned so a restarted worker recovers workflows started by the previous release. A change to the
# steps a workflow runs needs DBOS.patch_async() (DBOS docs, "Upgrading workflow code").
APPLICATION_VERSION = "1"

SHUTDOWN_GRACE_SECONDS = 8  # under docker stop's 10 s; DBOS recovers whatever was in flight


def on_stop_signal(stop: asyncio.Event) -> None:
    """First SIGINT or SIGTERM: stop gracefully, but never for longer than the grace period.
    A second one exits at once."""
    if stop.is_set():
        os._exit(1)
    stop.set()
    # ponytail: a stopped worker hung once (2026-11-12) and it did not reproduce; bound it anyway.
    deadline = threading.Timer(SHUTDOWN_GRACE_SECONDS, os._exit, args=(1,))
    deadline.daemon = True  # a clean shutdown exits without waiting for it
    deadline.start()


# Cron in UTC. Applied at every start: entries are created or replaced by name.
SCHEDULES: list[ScheduleInput] = [
    {"schedule_name": "auth.purge_expired", "workflow_fn": purge_expired, "schedule": "0 * * * *"},
]


async def run() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.env != "dev")  # before DBOS, see logging.py
    configure_tracing("studypilot-worker")
    log = structlog.get_logger("studypilot.worker")
    if not settings.anthropic_api_key.get_secret_value():  # env is read once, at start
        log.warning(
            "anthropic_api_key_missing", hint="every Claude call fails; set it, then restart"
        )
    if not settings.openai_api_key.get_secret_value():
        log.warning(
            "openai_api_key_missing", hint="question verification fails; set it, then restart"
        )
    DBOS(
        config={
            "name": "studypilot",
            "system_database_url": settings.dbos_system_database_url,
            "application_version": APPLICATION_VERSION,
        }
    )
    DBOS.launch()  # inside the running loop, so DBOS runs queued coroutine workflows on it
    await register_queues()
    await DBOS.apply_schedules_async(SCHEDULES)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, on_stop_signal, stop)
    try:
        await run_dispatcher(stop)
    finally:
        DBOS.destroy()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
