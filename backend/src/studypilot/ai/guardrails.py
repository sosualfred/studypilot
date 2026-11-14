"""Output checks shared by the agents' modules (AI.md 10)."""

import re

DASH = re.compile(r"\s*\u2014\s*|\s+\u2013\s+")  # an em dash, or a spaced en dash used as one


def plain_dashes(text: str) -> str:
    """Em dashes as commas (`user_settings.style.avoid_em_dashes`)."""
    return DASH.sub(", ", text)
