"""Cache de respostas: exato (chave pela pergunta) e semântico (pgvector).

Uma resposta só é reaproveitada dentro do escopo em que foi gerada. O escopo reúne tudo de que a resposta
depende além da pergunta: a empresa, a versão da base de conhecimento dela, o dia e as regras do assistente
(modelo, prompt e política de conteúdo). Respostas sobre a situação do colaborador não têm escopo possível,
porque a verdade delas mora no sistema de RH: quem chama não as lê nem as grava aqui (ver `main.ask`).
"""

import hashlib
import re

from psycopg.types.json import Jsonb

from . import config, db, guard, prompt

RULES = hashlib.sha256("\n".join([config.CHAT_MODEL, config.EMBEDDING_MODEL, prompt.MANUAL,
                                  guard.POLICY_ID]).encode()).hexdigest()[:8]


def normalize(question: str) -> str:
    return re.sub(r"\s+", " ", question).strip().lower()


def current_scope(tenant_id: str) -> str:
    """Lido uma vez, no começo da requisição: se a base mudar no meio do caminho, a resposta é gravada
    com a versão antiga e nunca mais é lida."""
    with db.connect() as conn:
        row = conn.execute("SELECT version FROM knowledge_version WHERE tenant_id = %s", (tenant_id,)).fetchone()
    return f"{tenant_id}|base-{row[0] if row else 0}|{prompt.now():%Y-%m-%d}|regras-{RULES}"


def exact_key(scope: str, question: str) -> str:
    return hashlib.sha256(f"{scope}\n{normalize(question)}".encode()).hexdigest()


def get_exact(scope: str, question: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT response FROM answer_cache WHERE cache_key = %s",
                           (exact_key(scope, question),)).fetchone()
    return row[0] if row else None


def put_exact(scope: str, tenant_id: str, question: str, response: dict) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO answer_cache (cache_key, tenant_id, scope, question, response) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (cache_key) DO UPDATE SET response = EXCLUDED.response, created_at = NOW()",
            (exact_key(scope, question), tenant_id, scope, question, Jsonb(response)),
        )


def get_semantic(scope: str, embedding: list[float]) -> tuple[dict, float] | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
            "WHERE scope = %s ORDER BY embedding <=> %s::vector LIMIT 1",
            (db.vector_literal(embedding), scope, db.vector_literal(embedding)),
        ).fetchone()
    if row and row[1] >= config.SEMANTIC_CACHE_THRESHOLD:
        return row[0], float(row[1])
    return None


def put_semantic(scope: str, tenant_id: str, question: str, embedding: list[float], response: dict) -> None:
    with db.connect() as conn:
        conn.execute("INSERT INTO semantic_cache (tenant_id, scope, question, embedding, response) "
                     "VALUES (%s, %s, %s, %s::vector, %s)",
                     (tenant_id, scope, question, db.vector_literal(embedding), Jsonb(response)))
