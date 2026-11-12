"""OpenTelemetry for agent runs, exported over OTLP to Langfuse (AI.md 12). Without
OTEL_EXPORTER_OTLP_ENDPOINT nothing is set up and spans go nowhere."""

from pydantic_ai import Agent
from pydantic_ai.models.instrumented import InstrumentationSettings

from studypilot.core.config import get_settings


def configure_tracing(service: str) -> bool:
    """Returns whether tracing is on. Spans carry no message content: prompts, images and
    student answers stay in Postgres."""
    if not get_settings().otel_exporter_otlp_endpoint:
        return False
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    # The exporter reads OTEL_EXPORTER_OTLP_ENDPOINT and OTEL_EXPORTER_OTLP_HEADERS itself.
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    Agent.instrument_all(
        InstrumentationSettings(
            tracer_provider=provider, include_content=False, include_binary_content=False
        )
    )
    return True
