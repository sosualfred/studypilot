"""Materials agents (AI.md 5)."""

from studypilot.ai.agents import define_agent
from studypilot.materials.ai_schemas import (
    ChunkTagBatch,
    NoteDraft,
    PageTranscription,
    TopicProposal,
)

page_transcriber = define_agent(
    "page_transcriber",
    output_type=PageTranscription,
    deps_type=type(None),
    prompt="materials/prompts/page_transcriber.v1.md",
    durable=True,
)

topic_tagger = define_agent(
    "topic_tagger",
    output_type=ChunkTagBatch,
    deps_type=type(None),
    prompt="materials/prompts/topic_tagger.v1.md",
    durable=True,
)

note_writer = define_agent(
    "note_writer",
    output_type=NoteDraft,
    deps_type=type(None),
    prompt="materials/prompts/note_writer.v1.md",
    durable=True,
)

# Runs in the API process while the user waits for suggestions, like explain mode (AI.md 4.4).
topic_proposer = define_agent(
    "topic_proposer",
    output_type=TopicProposal,
    deps_type=type(None),
    prompt="materials/prompts/topic_proposer.v1.md",
    durable=False,
)
