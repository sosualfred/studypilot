"""Practice agents (AI.md 5). The two verifiers run on another provider than the generator
(ADR-009), so a mistake one model family makes is less likely to pass both."""

from studypilot.ai.agents import define_agent
from studypilot.practice.ai_schemas import BlindSolution, KeyCheck, QuestionDraft

question_generator = define_agent(
    "question_generator",
    output_type=QuestionDraft,
    deps_type=type(None),
    prompt="practice/prompts/question_generator.v1.md",
    durable=True,
)
blind_solver = define_agent(
    "blind_solver",
    output_type=BlindSolution,
    deps_type=type(None),
    prompt="practice/prompts/blind_solver.v2.md",
    durable=True,
)
key_checker = define_agent(
    "key_checker",
    output_type=KeyCheck,
    deps_type=type(None),
    prompt="practice/prompts/key_checker.v2.md",
    durable=True,
)
