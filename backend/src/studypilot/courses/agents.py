"""Courses agents (AI.md 5)."""

from studypilot.ai.agents import define_agent
from studypilot.courses.ai_schemas import OutlineExtraction

outline_extractor = define_agent(
    "outline_extractor",
    output_type=OutlineExtraction,
    deps_type=type(None),  # the context goes in the prompt, so the instructions stay cacheable
    prompt="courses/prompts/outline_extractor.v1.md",
    durable=True,
)
