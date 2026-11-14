"""`define_agent`: the one place agents are built (AI.md 4.1)."""

from dataclasses import dataclass
from typing import Any

from pydantic_ai import Agent, PromptedOutput
from pydantic_ai.capabilities import AbstractCapability, WebFetch, WebSearch
from pydantic_ai.durable_exec.dbos import DBOSDurability

from studypilot.ai.prompts import load_prompt
from studypilot.ai.registry import AgentSpec, get_registry


@dataclass(frozen=True)
class AgentInfo:
    spec: AgentSpec
    prompt_version: str
    instruction_chars: int  # for the budget pre-check estimate


_defined: dict[str, AgentInfo] = {}


def define_agent[DepsT, OutputT](
    name: str,
    *,
    output_type: type[OutputT],
    deps_type: type[DepsT],
    prompt: str,
    durable: bool = True,
) -> Agent[DepsT, OutputT]:
    """Build the agent from its `config/models.yaml` entry and prompt file. `durable` attaches
    DBOSDurability, so runs inside a DBOS workflow journal each model request as a step. Define
    agents at import time, before DBOS.launch(); names are unique and name the DBOS steps."""
    if name in _defined:
        raise ValueError(f"agent {name!r} is already defined")
    registry = get_registry()
    spec = registry.agents.get(name)
    if spec is None:
        raise ValueError(f"agent {name!r} is not in config/models.yaml")
    loaded = load_prompt(prompt)
    if loaded.agent != name:
        raise ValueError(f"agent {name!r} has a prompt file for {loaded.agent!r}")
    _, model = registry.model(spec.role)
    # Web search and fetch run on the provider's side, inside a model request, so a durable
    # agent journals them with it and a replay never searches again.
    capabilities: list[AbstractCapability[DepsT]] = [DBOSDurability()] if durable else []
    if spec.web_search:
        capabilities.append(WebSearch(max_uses=spec.web_search.max_uses))
    if spec.web_fetch:
        fetch = spec.web_fetch
        capabilities.append(
            WebFetch(max_uses=fetch.max_uses, max_content_tokens=fetch.max_content_tokens)
        )
    agent = Agent(
        model.pydantic_ai_id,
        name=name,
        # Prompted, not tool or native output: Sonnet 5.5 rejects a forced tool choice, and
        # Anthropic's strict native output rejects our schemas ("Schema is too complex") and
        # empties dict fields. Pydantic validates the JSON and retries on a bad reply.
        output_type=PromptedOutput(output_type),
        deps_type=deps_type,
        instructions=loaded.text,
        retries={"output": 2},
        defer_model_check=True,  # providers read API keys at run time
        capabilities=capabilities or None,
    )
    _defined[name] = AgentInfo(spec, loaded.version, len(loaded.text))
    return agent


def agent_info(agent: Agent[Any, Any]) -> AgentInfo:
    if agent.name is None or agent.name not in _defined:
        raise ValueError("agents are built with define_agent")
    return _defined[agent.name]
