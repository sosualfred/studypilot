"""Worker entry point: `python -m studypilot.worker`."""

import threading

from dbos import DBOS

from studypilot.core.config import get_settings


def main() -> None:
    DBOS(
        config={
            "name": "studypilot",
            "system_database_url": get_settings().dbos_system_database_url,
        }
    )
    DBOS.launch()  # logs "DBOS launched!"
    try:
        threading.Event().wait()  # ponytail: the P0-04 dispatcher loop replaces this idle wait
    finally:
        DBOS.destroy()


if __name__ == "__main__":
    main()
