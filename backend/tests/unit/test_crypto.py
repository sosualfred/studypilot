import os

import pytest
from cryptography.exceptions import InvalidTag

from studypilot.core.crypto import KeyRing, row_aad

K1, K2 = os.urandom(32), os.urandom(32)
AAD = row_aad("oauth_credentials", "refresh_token", "user-1", "row-1")


def test_round_trip_uses_a_fresh_nonce() -> None:
    ring = KeyRing({"k1": K1}, "k1")
    a, b = ring.encrypt("1//refresh", AAD), ring.encrypt("1//refresh", AAD)
    assert a.nonce != b.nonce
    assert a.ct != b.ct
    assert ring.decrypt(*a, AAD) == "1//refresh"


def test_wrong_aad_fails() -> None:
    ring = KeyRing({"k1": K1}, "k1")
    c = ring.encrypt("1//refresh", AAD)
    with pytest.raises(InvalidTag):
        ring.decrypt(*c, row_aad("oauth_credentials", "refresh_token", "user-1", "row-2"))


def test_tampered_ciphertext_fails() -> None:
    ring = KeyRing({"k1": K1}, "k1")
    ct, nonce, kid = ring.encrypt("1//refresh", AAD)
    with pytest.raises(InvalidTag):
        ring.decrypt(bytes([ct[0] ^ 1]) + ct[1:], nonce, kid, AAD)


def test_old_kid_decrypts_after_rotation() -> None:
    old = KeyRing({"k1": K1}, "k1").encrypt("1//refresh", AAD)
    rotated = KeyRing({"k1": K1, "k2": K2}, "k2")
    assert rotated.decrypt(*old, AAD) == "1//refresh"
    assert rotated.encrypt("x", AAD).kid == "k2"


def test_key_ring_validation() -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        KeyRing({"k1": b"short"}, "k1")
    with pytest.raises(ValueError, match="not in the key ring"):
        KeyRing({"k1": K1}, "k2")
