"""AES-256-GCM with a key ring (AUTH_SECURITY.md 8).

AAD binds a ciphertext to its row, so a ciphertext copied into another row fails to decrypt.
"""

import base64
import os
from functools import lru_cache
from typing import NamedTuple

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from studypilot.core.config import get_settings


class Ciphertext(NamedTuple):
    ct: bytes
    nonce: bytes
    kid: str


def row_aad(table: str, column: str, user_id: object, row_id: object) -> str:
    return f"{table}:{column}:{user_id}:{row_id}"


class KeyRing:
    def __init__(self, keys: dict[str, bytes], active_kid: str) -> None:
        bad = sorted(kid for kid, key in keys.items() if len(key) != 32)
        if bad:
            raise ValueError(f"encryption keys must be 32 bytes: {bad}")
        if active_kid not in keys:
            raise ValueError(f"active key id {active_kid!r} is not in the key ring")
        self._keys = {kid: AESGCM(key) for kid, key in keys.items()}
        self.active_kid = active_kid

    def encrypt(self, plaintext: str, aad: str) -> Ciphertext:
        nonce = os.urandom(12)
        ct = self._keys[self.active_kid].encrypt(nonce, plaintext.encode(), aad.encode())
        return Ciphertext(ct, nonce, self.active_kid)

    def decrypt(self, ct: bytes, nonce: bytes, kid: str, aad: str) -> str:
        """Raises cryptography's InvalidTag on a wrong key, wrong AAD or tampered ciphertext."""
        if kid not in self._keys:
            raise ValueError(f"unknown key id {kid!r}")
        return self._keys[kid].decrypt(nonce, ct, aad.encode()).decode()


@lru_cache
def get_keyring() -> KeyRing:
    s = get_settings()
    keys = {kid: base64.b64decode(v.get_secret_value()) for kid, v in s.enc_keys.items()}
    return KeyRing(keys, s.enc_active_kid)
