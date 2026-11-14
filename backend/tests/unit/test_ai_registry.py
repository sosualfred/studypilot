"""Model registry, run cost (ALGORITHMS.md 17 golden cases) and prompt versions."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError
from pydantic_ai.usage import RunUsage

from studypilot.ai import prompts, registry
from studypilot.ai.budget import Tokens, cost_usd
from studypilot.ai.run import _model_settings  # pyright: ignore[reportPrivateUsage]
from studypilot.ai.telemetry import configure_tracing

TODAY = date(2026, 11, 12)


def test_cost_golden_case() -> None:
    tokens = Tokens(input=10_000, cache_read=2_000, output=1_000)
    assert cost_usd("claude-sonnet-5-5", tokens, on=TODAY) == Decimal("0.030200")
    assert cost_usd("claude-sonnet-5-5", tokens, on=TODAY, batch=True) == Decimal("0.015100")


def test_haiku_long_prompt_tier_counts_cache_tokens() -> None:
    at_limit = Tokens(input=90_000, cache_read=10_000, output=1_000)  # 100,000: not over
    assert cost_usd("claude-haiku-5-5", at_limit, on=TODAY) == Decimal("0.009600")
    over = Tokens(input=90_000, cache_read=20_000, output=1_000)
    assert cost_usd("claude-haiku-5-5", over, on=TODAY) == Decimal("0.048500")
    two_requests = Tokens(input=180_000, cache_read=20_000, output=1_000)  # 100,000 each
    assert cost_usd("claude-haiku-5-5", two_requests, on=TODAY, requests=2) == Decimal("0.018700")


def test_gemini_price_schedule_and_web_search() -> None:
    million_in = Tokens(input=1_000_000)
    assert cost_usd("gemini-flash", million_in, on=date(2026, 12, 31)) == Decimal("0.750000")
    assert cost_usd("gemini-flash", million_in, on=date(2027, 1, 1)) == Decimal("1.500000")
    assert cost_usd("claude-haiku-5-5", Tokens(web_searches=3), on=TODAY) == Decimal("0.030000")


def test_openai_runs_store_nothing_and_take_the_reasoning_effort() -> None:
    real = registry.get_registry()
    solver, model = real.agents["blind_solver"], real.models["gpt-6.1-terra"]
    assert _model_settings(solver, model) == {
        "max_tokens": 4000,
        "openai_store": False,
        "openai_reasoning_effort": "medium",
    }
    tier = Tokens(input=272_001, output=1_000)
    assert cost_usd("gpt-6.1-terra", tier, on=TODAY) == Decimal("0.551502")


def test_tokens_split_cache_reads_and_writes_out_of_input() -> None:
    usage = RunUsage(
        input_tokens=12_500,
        cache_read_tokens=2_000,
        cache_write_tokens=500,
        cache_write_1h_tokens=100,
        output_tokens=1_000,
        details={"web_search_requests": 2},
    )
    assert Tokens.from_usage(usage) == Tokens(
        input=10_000,
        cache_write_5m=400,
        cache_write_1h=100,
        cache_read=2_000,
        output=1_000,
        web_searches=2,
    )


def test_registry_checks_roles_models_and_budgets() -> None:
    real = registry.get_registry()
    assert real.model("strong") == ("claude-sonnet-5-5", real.models["claude-sonnet-5-5"])
    assert real.limit("_total") == Decimal(25)
    data = yaml.safe_load(registry.CONFIG.read_text())
    data["agents"]["broken"] = {"role": "nope", "feature": "nowhere", "max_output_tokens": 1}
    with pytest.raises(ValidationError, match=r"unknown role nope.*feature nowhere has no budget"):
        registry.Registry.model_validate(data)


def test_prompt_versions(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(prompts, "PACKAGE", tmp_path)
    (tmp_path / "capture" / "prompts").mkdir(parents=True)
    (tmp_path / "capture" / "prompts" / "deadline_extractor.v3.md").write_text("Extract.")
    loaded = prompts.load_prompt("capture/prompts/deadline_extractor.v3.md")
    assert (loaded.agent, loaded.text) == ("deadline_extractor", "Extract.")
    assert loaded.version.startswith("deadline_extractor.v3@")
    assert len(loaded.version.split("@")[1]) == 12
    with pytest.raises(ValueError, match=r"<agent>\.v<N>\.md"):
        prompts.load_prompt("capture/deadline_extractor.md")


def test_tracing_is_off_without_an_endpoint() -> None:
    assert configure_tracing("test") is False
