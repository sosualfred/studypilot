"""Pure auth helpers."""

import pytest

from studypilot.auth.google import pkce_challenge
from studypilot.auth.router import safe_next


def test_pkce_challenge_matches_rfc_7636_appendix_b() -> None:
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert pkce_challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


@pytest.mark.parametrize("path", ["/", "/capture", "/capture/0193?tab=review#top"])
def test_safe_next_keeps_relative_paths(path: str) -> None:
    assert safe_next(path) == path


@pytest.mark.parametrize(
    "path",
    [
        "//evil.com",
        "/\\evil.com",
        "/ok\\..",
        "https://evil.com",
        "capture",
        "",
        "/a\r\nSet-Cookie: x",
    ],
)
def test_safe_next_refuses_other_origins(path: str) -> None:
    assert safe_next(path) is None
