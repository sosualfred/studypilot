"""Worker entry point: `python -m studypilot.worker`."""

import threading

from dbos import DBOS

import studypilot.models  # noqa: F401  # pyright: ignore[reportUnusedImport]  # full metadata
from studypilot.core.config import get_settings
from studypilot.core.logging import configure_logging


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.env != "dev")  # before DBOS, see logging.py
    DBOS(config={"name": "studypilot", "system_database_url": settings.dbos_system_database_url})
    DBOS.launch()  # logs "DBOS launched!"
    try:
        threading.Event().wait()  # ponytail: the P0-04 dispatcher loop replaces this idle wait
    finally:
        DBOS.destroy()


if __name__ == "__main__":
    main()
