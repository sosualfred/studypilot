"""Output checks shared by the agents' modules (AI.md 10)."""

import re

DASH = re.compile(r"\s*\u2014\s*|\s+\u2013\s+")  # an em dash, or a spaced en dash used as one


def plain_dashes(text: str) -> str:
    """Em dashes as commas (`user_settings.style.avoid_em_dashes`)."""
    return DASH.sub(", ", text)


# Claude writes its web search citations as <cite index="1-2">...</cite> even inside JSON, and
# drafts sometimes repeat passage numbers in the text: [C3], (C4, C7). Sources travel in their
# own fields, so these marks are noise in a note. Bare [3] stays: it can be code or math.
CITE_TAG = re.compile(r"</?cite\b[^>]*>")
PASSAGE_MARK = re.compile(r"\s?[\[(]C\d+(?:\s*[,;]\s*C\d+)*[\])]")


def no_cite_marks(text: str) -> str:
    """The text without citation tags or passage numbers."""
    return PASSAGE_MARK.sub("", CITE_TAG.sub("", text))
