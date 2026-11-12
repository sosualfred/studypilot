"""Materials agents (AI.md 5)."""

from studypilot.ai.agents import define_agent
from studypilot.materials.ai_schemas import PageTranscription

page_transcriber = define_agent(
    "page_transcriber",
    output_type=PageTranscription,
    deps_type=type(None),
    prompt="materials/prompts/page_transcriber.v1.md",
    durable=True,
)
