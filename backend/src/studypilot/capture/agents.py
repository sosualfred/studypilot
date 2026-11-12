"""Capture agents (AI.md 5)."""

from studypilot.ai.agents import define_agent
from studypilot.capture.ai_schemas import DeadlineExtraction

deadline_extractor = define_agent(
    "deadline_extractor",
    output_type=DeadlineExtraction,
    deps_type=type(None),  # the context goes in the prompt, so the instructions stay cacheable
    prompt="capture/prompts/deadline_extractor.v1.md",
    durable=True,
)
