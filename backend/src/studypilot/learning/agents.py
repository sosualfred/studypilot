"""Learning agents (AI.md 5)."""

from studypilot.ai.agents import define_agent
from studypilot.learning.ai_schemas import FlashcardBatch

flashcard_maker = define_agent(
    "flashcard_maker",
    output_type=FlashcardBatch,
    deps_type=type(None),
    prompt="learning/prompts/flashcard_maker.v1.md",
    durable=True,
)
