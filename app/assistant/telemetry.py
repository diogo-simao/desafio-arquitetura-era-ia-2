"""Traces da aplicação, exportados por OTLP/HTTP para o OpenTelemetry Collector.

A aplicação decide o que capturar (`record_content`). O Collector redige CPF e salário do que chegar a ele.
"""

from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Span, SpanKind, Status, StatusCode

from . import config


def setup() -> None:
    resource = Resource.create({"service.name": config.OTEL_SERVICE_NAME,
                                "deployment.environment.name": config.APP_ENV})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=f"{config.OTEL_EXPORTER_OTLP_ENDPOINT}/v1/traces")
    provider.add_span_processor(BatchSpanProcessor(exporter, schedule_delay_millis=1000))
    trace.set_tracer_provider(provider)


tracer = trace.get_tracer("assistant")


@contextmanager
def span(name: str, kind: SpanKind = SpanKind.INTERNAL):
    """Um span por etapa. Num erro, registra só o tipo: a mensagem de uma exceção pode carregar conteúdo."""
    with tracer.start_as_current_span(name, kind=kind, record_exception=False,
                                      set_status_on_exception=False) as current:
        try:
            yield current
        except Exception as exc:
            current.set_attribute("error.type", type(exc).__name__)
            current.set_status(Status(StatusCode.ERROR))
            raise


def record_content(current: Span, key: str, value: str) -> None:
    """Único ponto por onde pergunta, mensagens e resposta entram num trace."""
    if config.CAPTURE_CONTENT:
        current.set_attribute(key, value)
