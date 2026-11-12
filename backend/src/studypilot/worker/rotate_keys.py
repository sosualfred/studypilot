"""`just rotate-keys`: re-encrypt stored secrets with SP_ENC_ACTIVE_KID (AUTH_SECURITY.md 8).

Add the new key to SP_ENC_KEYS, switch SP_ENC_ACTIVE_KID, run this, check that a second run
reports 0, then remove the old key.
"""

import asyncio

from sqlalchemy import select

import studypilot.models  # noqa: F401  # pyright: ignore[reportUnusedImport]  # full metadata
from studypilot.auth.models import OAuthCredential
from studypilot.auth.service import reencrypt
from studypilot.core.crypto import get_keyring
from studypilot.core.db import transaction


async def rotate() -> int:
    """Re-encrypt every credential still holding tokens under another key; returns the count."""
    active = get_keyring().active_kid
    async with transaction() as db:
        rows = await db.scalars(
            select(OAuthCredential)
            .where(OAuthCredential.key_id != active, OAuthCredential.refresh_token_ct != b"")
            .with_for_update()
        )
        count = 0
        for cred in rows:
            reencrypt(cred)
            count += 1
    return count


def main() -> None:
    count = asyncio.run(rotate())
    print(f"re-encrypted {count} credential(s) with key {get_keyring().active_kid!r}")


if __name__ == "__main__":
    main()
