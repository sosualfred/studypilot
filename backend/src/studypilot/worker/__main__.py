"""Worker entry point: `python -m studypilot.worker`."""

import asyncio
import signal

import structlog
from dbos import DBOS, ScheduleInput

import studypilot.calendar.consumers  # pyright: ignore[reportUnusedImport]
import studypilot.capture.consumers  # pyright: ignore[reportUnusedImport]
import studypilot.models  # noqa: F401  # pyright: ignore[reportUnusedImport]  # full metadata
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

# Cron in UTC. Applied at every start: entries are created or replaced by name.
SCHEDULES: list[ScheduleInput] = [
    {"schedule_name": "auth.purge_expired", "workflow_fn": purge_expired, "schedule": "0 * * * *"},
]


async def run() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.env != "dev")  # before DBOS, see logging.py
    configure_tracing("studypilot-worker")
    if not settings.anthropic_api_key.get_secret_value():  # env is read once, at start
        structlog.get_logger("studypilot.worker").warning(
            "anthropic_api_key_missing", hint="every Claude call fails; set it, then restart"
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
        loop.add_signal_handler(sig, stop.set)
    try:
        await run_dispatcher(stop)
    finally:
        DBOS.destroy()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
