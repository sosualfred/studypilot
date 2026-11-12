"""Prompt files `<module>/prompts/<agent>.v<N>.md`, versioned as `<agent>.v<N>@<sha256 prefix>`
(AI.md 9)."""

import hashlib
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]  # src/studypilot
_NAME = re.compile(r"(?P<agent>[a-z][a-z0-9_]*)\.v(?P<n>[1-9][0-9]*)\.md")


@dataclass(frozen=True)
class Prompt:
    agent: str
    text: str
    version: str  # recorded in ai_runs.prompt_version


@cache
def load_prompt(path: str) -> Prompt:
    """Load a prompt by its path under `studypilot/`, e.g. "capture/prompts/x.v1.md"."""
    file = PACKAGE / path
    match = _NAME.fullmatch(file.name)
    if match is None or file.parent.name != "prompts":
        raise ValueError(f"prompt files are <module>/prompts/<agent>.v<N>.md, got {path!r}")
    text = file.read_text(encoding="utf-8")
    digest = hashlib.sha256(text.encode()).hexdigest()[:12]
    return Prompt(match["agent"], text, f"{match['agent']}.v{match['n']}@{digest}")
