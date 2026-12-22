import json

import httpx
from opentelemetry.trace import SpanKind

from . import config, telemetry

_client = httpx.Client(
    base_url=config.PROVIDER_BASE_URL,
    headers={"Authorization": f"Bearer {config.PROVIDER_API_KEY}"},
    timeout=20.0,
)


def _as_semconv(role: str, content: str) -> dict:
    """Formato de mensagem das GenAI semantic conventions."""
    return {"role": role, "parts": [{"type": "text", "content": content}]}


def chat(messages: list[dict]) -> str:
    """Devolve o texto gerado. O uso de tokens fica no span da chamada."""
    with telemetry.span(f"chat {config.CHAT_MODEL}", SpanKind.CLIENT) as span:
        span.set_attribute("gen_ai.operation.name", "chat")
        span.set_attribute("gen_ai.provider.name", "openai")
        span.set_attribute("gen_ai.request.model", config.CHAT_MODEL)
        telemetry.record_content(span, "gen_ai.input.messages", json.dumps(
            [_as_semconv(m["role"], m["content"]) for m in messages], ensure_ascii=False))
        response = _client.post("/chat/completions", json={"model": config.CHAT_MODEL, "messages": messages})
        response.raise_for_status()
        body = response.json()
        text, usage = body["choices"][0]["message"]["content"], body.get("usage", {})
        span.set_attribute("gen_ai.usage.input_tokens", usage.get("prompt_tokens", 0))
        span.set_attribute("gen_ai.usage.output_tokens", usage.get("completion_tokens", 0))
        span.set_attribute("gen_ai.usage.cache_read.input_tokens",
                           (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0))
        telemetry.record_content(span, "gen_ai.output.messages", json.dumps(
            [_as_semconv("assistant", text)], ensure_ascii=False))
        return text


def embed(texts: list[str]) -> list[list[float]]:
    with telemetry.span(f"embeddings {config.EMBEDDING_MODEL}", SpanKind.CLIENT) as span:
        span.set_attribute("gen_ai.operation.name", "embeddings")
        span.set_attribute("gen_ai.provider.name", "openai")
        span.set_attribute("gen_ai.request.model", config.EMBEDDING_MODEL)
        response = _client.post("/embeddings", json={"model": config.EMBEDDING_MODEL, "input": texts})
        response.raise_for_status()
        body = response.json()
        span.set_attribute("gen_ai.usage.input_tokens", body.get("usage", {}).get("prompt_tokens", 0))
    data = sorted(body["data"], key=lambda item: item["index"])
    return [item["embedding"] for item in data]
