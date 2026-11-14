"""`run_structured`: every background agent run goes through here (AI.md 4.3)."""

import time
from collections.abc import Sequence
from dataclasses import replace
from uuid import UUID

from dbos import DBOS
from opentelemetry import trace
from pydantic_ai import Agent
from pydantic_ai.exceptions import AgentRunError, ModelAPIError, UnexpectedModelBehavior, UserError
from pydantic_ai.messages import UserContent
from pydantic_ai.models.anthropic import AnthropicModelSettings
from pydantic_ai.models.openai import OpenAIResponsesModelSettings
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RunUsage, UsageLimits

from studypilot.ai.agents import agent_info
from studypilot.ai.budget import Tokens, precheck
from studypilot.ai.ledger import RunRecord, record_run
from studypilot.ai.models import ModelProvider, RunStatus
from studypilot.ai.registry import AgentSpec, ModelSpec, get_registry
from studypilot.core.errors import BudgetExhausted

# ponytail: images and documents count as a flat ~1,600 tokens each in the pre-check estimate
# (about one 1092 px image); size them properly if estimates for many-page captures matter.
BINARY_PART_TOKENS = 1600


def _estimate_prompt_tokens(instruction_chars: int, prompt: str | Sequence[UserContent]) -> int:
    """Characters divided by 4, plus a flat size per image or document."""
    parts = [prompt] if isinstance(prompt, str) else prompt
    chars = instruction_chars + sum(len(p) for p in parts if isinstance(p, str))
    return chars // 4 + BINARY_PART_TOKENS * sum(not isinstance(p, str) for p in parts)


def _model_settings(spec: AgentSpec, model: ModelSpec) -> ModelSettings:
    if model.provider == ModelProvider.openai:
        # Not stored as response state on OpenAI's side (30 days by default); every request
        # sends its whole conversation anyway.
        openai = OpenAIResponsesModelSettings(max_tokens=spec.max_output_tokens, openai_store=False)
        if spec.effort:
            openai["openai_reasoning_effort"] = spec.effort
        return openai
    if model.provider != ModelProvider.anthropic:
        return ModelSettings(max_tokens=spec.max_output_tokens)
    settings = AnthropicModelSettings(
        max_tokens=spec.max_output_tokens, anthropic_cache_instructions=True
    )
    if spec.effort:
        settings["anthropic_effort"] = spec.effort
    return settings


def _limits(spec: AgentSpec) -> UsageLimits:
    return UsageLimits(request_limit=4, output_tokens_limit=spec.max_output_tokens)


def _trace_id() -> str | None:
    context = trace.get_current_span().get_span_context()
    return format(context.trace_id, "032x") if context.is_valid else None


async def run_structured[DepsT, OutputT](
    agent: Agent[DepsT, OutputT],
    prompt: str | Sequence[UserContent],
    *,
    deps: DepsT,
    user_id: UUID,
) -> OutputT:
    """Pick the model (role, then the budget downgrade), check budgets, run with hard limits and
    record the run in `ai_runs`. Inside a DBOS workflow the check and the record are steps and
    the model calls are journaled, so a replay never pays twice."""
    info = agent_info(agent)
    spec, name = info.spec, str(agent.name)
    registry = get_registry()
    role_model, role_spec = registry.model(spec.role)
    base = RunRecord(
        user_id=user_id,
        agent=name,
        feature=spec.feature,
        model=role_model,
        provider=role_spec.provider,
        prompt_version=info.prompt_version,
        status=RunStatus.blocked_budget,
        workflow_id=DBOS.workflow_id,
    )
    estimate = _estimate_prompt_tokens(info.instruction_chars, prompt)
    try:
        model_key = await precheck(user_id, name, estimate)
    except BudgetExhausted:
        await record_run(replace(base, error_code="budget_exhausted"))
        raise
    model = registry.models[model_key]
    usage = RunUsage()  # filled as the run goes, so failed runs are priced too
    status, error_code = RunStatus.ok, None
    started = time.monotonic()
    try:
        result = await agent.run(
            prompt,
            deps=deps,
            model=model.pydantic_ai_id,
            usage=usage,
            usage_limits=_limits(spec),
            model_settings=_model_settings(spec, model),
        )
        return result.output
    except UnexpectedModelBehavior as e:  # output validation retries used up, among others
        status, error_code = RunStatus.validation_failed, type(e).__name__
        raise
    except Exception as e:
        status, error_code = RunStatus.error, type(e).__name__
        raise
    finally:
        await record_run(
            replace(
                base,
                model=model_key,
                provider=model.provider,
                status=status,
                tokens=Tokens.from_usage(usage),
                requests=max(usage.requests, 1),
                latency_ms=round((time.monotonic() - started) * 1000),
                error_code=error_code,
                trace_id=_trace_id(),
            )
        )


async def run_unmetered[DepsT, OutputT](
    agent: Agent[DepsT, OutputT], prompt: str | Sequence[UserContent], *, deps: DepsT
) -> OutputT:
    """The role's model with the production settings and limits, but no budget check and no
    `ai_runs` row. Only for `just evals`, which runs on the developer's keys with no user."""
    spec = agent_info(agent).spec
    _, model = get_registry().model(spec.role)
    result = await agent.run(
        prompt,
        deps=deps,
        model=model.pydantic_ai_id,
        usage_limits=_limits(spec),
        model_settings=_model_settings(spec, model),
    )
    return result.output


def failure_reason(error: Exception) -> str:
    """The reason code a failed extraction stores and emits (CaptureFailed, OutlineFailed)."""
    if isinstance(error, BudgetExhausted):
        return "budget_exhausted"
    if isinstance(error, ModelAPIError):
        return "model_unavailable"
    if isinstance(error, AgentRunError):
        return "invalid_output"
    return "error"


def failure_detail(error: Exception) -> str | None:
    """For logs: the provider's status and error body, or a setup hint. Never the prompt or the
    output, which can quote the user's documents."""
    return str(error)[:500] if isinstance(error, ModelAPIError | UserError) else None
