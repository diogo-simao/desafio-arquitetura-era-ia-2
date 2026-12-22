import json
import logging
from contextlib import asynccontextmanager
from dataclasses import asdict

from fastapi import FastAPI, Header, HTTPException
from opentelemetry.trace import SpanKind

from . import cache, db, guard, hr, knowledge, llm, retrieval, telemetry
from .prompt import build_messages
from .schemas import AskRequest, AskResponse, DocumentRequest

# Entregue no lugar de uma resposta barrada na saída. É a mesma frase do modelo quando não acha a informação.
NOT_FOUND = "Não encontrei essa informação nos documentos da sua empresa."

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("assistant.main")


@asynccontextmanager
async def lifespan(_: FastAPI):
    telemetry.setup()
    db.init()
    knowledge.seed()
    yield


app = FastAPI(title="Vereda RH - assistente", lifespan=lifespan)


def require_tenant(tenant_id: str | None) -> str:
    if not tenant_id:
        raise HTTPException(status_code=401, detail="tenant não identificado")
    return tenant_id


def require_hr(role: str | None) -> None:
    if role != "hr":
        raise HTTPException(status_code=403, detail="apenas o RH da empresa pode gerenciar documentos")


def parse_model_output(text: str) -> tuple[str, list[str]]:
    try:
        data = json.loads(text)
        return str(data["answer"]), [str(s) for s in data.get("sources", [])]
    except (ValueError, KeyError, TypeError):
        return text, []


@app.get("/health")
def health():
    return {"status": "ok"}


def lookup(scope: str, question: str, personal: bool) -> tuple[dict | None, str, list[float] | None]:
    """Consulta os dois caches. Devolve a resposta guardada, a origem e o embedding, quando foi calculado."""
    with telemetry.span("cache.lookup") as span:
        if personal:
            # A verdade está no sistema de RH e muda sem avisar: esta pergunta nunca usa o cache de respostas.
            span.set_attribute("app.cache.result", "bypass")
            return None, "model", None
        cached = cache.get_exact(scope, question)
        if cached is not None:
            span.set_attribute("app.cache.result", "exact_cache")
            return cached, "exact_cache", None
        embedding = llm.embed([question])[0]
        semantic = cache.get_semantic(scope, embedding)
        if semantic is not None:
            response, similarity = semantic
            span.set_attribute("app.cache.result", "semantic_cache")
            span.set_attribute("app.cache.similarity", similarity)
            return response, "semantic_cache", embedding
        span.set_attribute("app.cache.result", "miss")
        return None, "model", embedding


def deliverable(answer: str, sources: list[dict], tenant_id: str) -> tuple[dict, bool]:
    """Última barreira: confere o que o modelo devolveu antes de chegar ao colaborador ou ao cache."""
    with telemetry.span("guard.output") as span:
        blocked = guard.violations(answer, tenant_id)
        span.set_attribute("app.guard.blocked", bool(blocked))
        if not blocked:
            return {"answer": answer, "sources": sources}, True
        span.set_attribute("app.guard.reasons", blocked)
        log.warning("resposta barrada na saída tenant=%s motivos=%s", tenant_id, blocked)
        return {"answer": NOT_FOUND, "sources": []}, False


@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest,
        x_tenant_id: str | None = Header(default=None),
        x_employee_id: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    question = body.question

    with telemetry.span("ask", SpanKind.SERVER) as span:
        span.set_attribute("app.tenant_id", tenant_id)
        span.set_attribute("app.employee_id", x_employee_id or "")
        telemetry.record_content(span, "app.question", question)

        personal = hr.is_personal(question)
        scope = cache.current_scope(tenant_id)
        stored, origin, embedding = lookup(scope, question, personal)
        span.set_attribute("app.origin", origin)
        if stored is not None:
            telemetry.record_content(span, "app.answer", stored["answer"])
            return {**stored, "origin": origin}

        if embedding is None:
            embedding = llm.embed([question])[0]
        employee = hr.get_employee(tenant_id, x_employee_id) if personal and x_employee_id else None
        chunks = retrieval.search(tenant_id, embedding)
        answer, cited = parse_model_output(llm.chat(build_messages(tenant_id, question, chunks, employee)))

        titles = {c["doc_id"]: c["title"] for c in chunks}
        sources = [{"document_id": doc_id, "title": titles[doc_id]} for doc_id in dict.fromkeys(cited)
                   if doc_id in titles]
        response, approved = deliverable(answer, sources, tenant_id)

        if approved and not personal:
            with telemetry.span("cache.store"):
                cache.put_exact(scope, tenant_id, question, response)
                cache.put_semantic(scope, tenant_id, question, embedding, response)

        telemetry.record_content(span, "app.answer", response["answer"])
        return {**response, "origin": origin}


@app.get("/admin/documents")
def list_documents(x_tenant_id: str | None = Header(default=None), x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    return knowledge.list_documents(tenant_id)


@app.post("/admin/documents")
def publish_document(body: DocumentRequest,
                     x_tenant_id: str | None = Header(default=None),
                     x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    knowledge.upsert_document(tenant_id, body.doc_id, body.title, body.content)
    summary = knowledge.reindex(tenant_id)
    # A publicação nunca é recusada; o RH recebe de volta o que não chega ao assistente, e por quê.
    _, _, withheld = knowledge.derive(tenant_id, body.doc_id, body.title, body.content)
    return {"doc_id": body.doc_id, "reindex": summary, "withheld": [asdict(w) for w in withheld]}


@app.delete("/admin/documents/{doc_id}")
def revoke_document(doc_id: str,
                    x_tenant_id: str | None = Header(default=None),
                    x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    if not knowledge.delete_document(tenant_id, doc_id):
        raise HTTPException(status_code=404, detail="documento não encontrado")
    return {"doc_id": doc_id, "reindex": knowledge.reindex(tenant_id)}
