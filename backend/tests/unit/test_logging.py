import json
import logging

import pytest
import structlog

from studypilot.core.logging import configure_logging


def test_secrets_are_redacted(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", json=True)
    structlog.get_logger("test").info(
        "token exchange failed: refresh_token=1//0gSecret&grant_type=refresh_token",
        access_token="ya29.secret",
        headers={"Authorization": "Bearer abc.def", "Accept": "application/json"},
        input_tokens=1200,
    )
    # httpx logs each request's URL at INFO, which a signed link would leak: kept below WARNING.
    logging.getLogger("httpx").info("GET https://files.example/x.pdf?Signature=s1gned")
    logging.getLogger("httpx").warning(
        "POST https://oauth2.googleapis.com/revoke?token=1//0gSecret"
    )

    out = capsys.readouterr().out
    assert "0gSecret" not in out
    assert "ya29" not in out
    assert "abc.def" not in out
    assert "s1gned" not in out
    first, second = (json.loads(line) for line in out.splitlines())
    assert "refresh_token=[REDACTED]" in first["event"]
    assert first["access_token"] == "[REDACTED]"
    assert first["headers"] == {"Authorization": "[REDACTED]", "Accept": "application/json"}
    assert first["input_tokens"] == 1200  # numbers under token-like keys stay
    assert second["event"].endswith("revoke?token=[REDACTED]")
