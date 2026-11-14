"""`just replay projection=fsrs user=<id>`: rebuild a user's projection from the event log
(EVENTS.md 6). The worker may keep running; the projection's rows stay locked until it commits."""

import asyncio
import sys
from collections.abc import Callable, Coroutine
from typing import Any
from uuid import UUID

import studypilot.models  # noqa: F401  # pyright: ignore[reportUnusedImport]  # full metadata
from studypilot.learning.service import replay_fsrs

# ponytail: mastery joins when M-13 builds it.
PROJECTIONS: dict[str, Callable[[UUID], Coroutine[Any, Any, int]]] = {"fsrs": replay_fsrs}
USAGE = f"usage: just replay projection={{{','.join(PROJECTIONS)}}} user=<user id>"


def main(argv: list[str]) -> int:
    args = {key: value for key, _, value in (a.partition("=") for a in argv)}
    try:
        replay, user_id = PROJECTIONS[args["projection"]], UUID(args["user"])
    except (KeyError, ValueError):
        print(USAGE, file=sys.stderr)
        return 2
    applied = asyncio.run(replay(user_id))
    print(f"replayed {args['projection']} for {user_id}: {applied} event(s) applied")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
