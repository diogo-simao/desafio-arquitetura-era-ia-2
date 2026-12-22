"""Base de conhecimento de cada empresa: documentos publicados pelo RH, chunking e indexação."""

import hashlib
import logging
from pathlib import Path

from . import config, db, guard, llm

log = logging.getLogger("assistant.knowledge")


def content_hash(title: str, content: str) -> str:
    return hashlib.sha256(f"{title}\n{content}".encode()).hexdigest()


def parse_markdown(text: str, fallback_title: str) -> tuple[str, str]:
    """Separa o front matter (só o campo title é lido) do corpo do documento."""
    title = fallback_title
    body = text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title" and value.strip():
                title = value.strip()
    return title, body.strip()


def chunk(title: str, content: str) -> list[str]:
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in content.splitlines():
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
        elif not line.startswith("# "):
            sections[-1][1].append(line)

    chunks = []
    for section, lines in sections:
        body = "\n".join(lines).strip()
        if not body:
            continue
        header = f"# {title} | {section}" if section else f"# {title}"
        current = ""
        for paragraph in body.split("\n\n"):
            if current and len(current) + len(paragraph) > config.CHUNK_MAX_CHARS:
                chunks.append(f"{header}\n{current.strip()}")
                current = ""
            current += paragraph + "\n\n"
        if current.strip():
            chunks.append(f"{header}\n{current.strip()}")
    return chunks


def upsert_document(tenant_id: str, doc_id: str, title: str, content: str) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO documents (tenant_id, doc_id, title, content, content_hash) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (tenant_id, doc_id) DO UPDATE SET title = EXCLUDED.title, content = EXCLUDED.content, "
            "content_hash = EXCLUDED.content_hash, updated_at = NOW()",
            (tenant_id, doc_id, title, content, content_hash(title, content)),
        )


def delete_document(tenant_id: str, doc_id: str) -> bool:
    with db.connect() as conn:
        deleted = conn.execute("DELETE FROM documents WHERE tenant_id = %s AND doc_id = %s",
                               (tenant_id, doc_id)).rowcount
    return deleted > 0


def list_documents(tenant_id: str) -> list[dict]:
    with db.connect() as conn:
        rows = conn.execute("SELECT doc_id, title, updated_at FROM documents WHERE tenant_id = %s ORDER BY doc_id",
                            (tenant_id,)).fetchall()
    return [{"doc_id": r[0], "title": r[1], "updated_at": r[2].isoformat()} for r in rows]


def derive(tenant_id: str, doc_id: str, title: str, content: str) -> tuple[str, list[str], list[guard.Withheld]]:
    """O que um documento leva ao índice: título, trechos e o que ficou retido. O original fica em `documents`."""
    title = " ".join(title.split())
    _, withheld = guard.admissible(title, tenant_id)
    # O título vai para o prompt e para as fontes da resposta; se não é admissível, o doc_id o substitui.
    safe_title = doc_id if withheld else title
    body, withheld_body = guard.admissible(content, tenant_id)
    return safe_title, chunk(safe_title, body), withheld + withheld_body


def reindex(tenant_id: str) -> dict:
    """Iguala o índice da empresa aos documentos dela e invalida as respostas derivadas da versão anterior.

    É idempotente: sem mudança nos documentos nem na política de conteúdo, nada é alterado, e os caches
    continuam valendo. Índice, versão da base e caches mudam na mesma transação.
    """
    summary = {"indexed": [], "unchanged": [], "removed": []}
    with db.connect() as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (tenant_id,))
        documents = conn.execute("SELECT doc_id, title, content, content_hash FROM documents WHERE tenant_id = %s",
                                 (tenant_id,)).fetchall()
        indexed = {r[0]: r[1] for r in conn.execute(
            "SELECT DISTINCT doc_id, doc_hash FROM chunks WHERE tenant_id = %s", (tenant_id,)).fetchall()}

        for doc_id in sorted(indexed.keys() - {d[0] for d in documents}):
            conn.execute("DELETE FROM chunks WHERE tenant_id = %s AND doc_id = %s", (tenant_id, doc_id))
            summary["removed"].append(doc_id)

        for doc_id, title, content, original_hash in documents:
            doc_hash = f"{original_hash}:{guard.POLICY_ID}"
            if indexed.get(doc_id) == doc_hash:
                summary["unchanged"].append(doc_id)
                continue
            safe_title, pieces, withheld = derive(tenant_id, doc_id, title, content)
            vectors = llm.embed(pieces) if pieces else []
            conn.execute("DELETE FROM chunks WHERE tenant_id = %s AND doc_id = %s", (tenant_id, doc_id))
            for ordinal, (text, vector) in enumerate(zip(pieces, vectors)):
                conn.execute(
                    "INSERT INTO chunks (tenant_id, doc_id, doc_hash, ordinal, title, content, embedding) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s::vector)",
                    (tenant_id, doc_id, doc_hash, ordinal, safe_title, text, db.vector_literal(vector)),
                )
            summary["indexed"].append(doc_id)
            if withheld:
                log.warning("conteúdo retido tenant=%s doc_id=%s motivos=%s", tenant_id, doc_id,
                            sorted({w.reason for w in withheld}))

        if summary["indexed"] or summary["removed"]:
            conn.execute("INSERT INTO knowledge_version (tenant_id, version) VALUES (%s, 1) "
                         "ON CONFLICT (tenant_id) DO UPDATE SET version = knowledge_version.version + 1", (tenant_id,))
            conn.execute("DELETE FROM answer_cache WHERE tenant_id = %s", (tenant_id,))
            conn.execute("DELETE FROM semantic_cache WHERE tenant_id = %s", (tenant_id,))
    log.info("reindex tenant=%s indexed=%s unchanged=%s removed=%s", tenant_id, summary["indexed"],
             summary["unchanged"], summary["removed"])
    return summary


def seed() -> None:
    """Carrega a base inicial quando o banco está vazio e deixa o índice de cada empresa em dia.

    A reindexação na subida refaz o índice quando a política de conteúdo muda entre duas versões da aplicação.
    """
    with db.connect() as conn:
        tenants = [r[0] for r in conn.execute("SELECT DISTINCT tenant_id FROM documents ORDER BY 1").fetchall()]
    if tenants:
        for tenant_id in tenants:
            reindex(tenant_id)
        return
    base = Path(config.KNOWLEDGE_BASE_DIR)
    for tenant_dir in sorted(p for p in base.iterdir() if p.is_dir()):
        for path in sorted(tenant_dir.glob("*.md")):
            title, body = parse_markdown(path.read_text(encoding="utf-8"), path.stem)
            upsert_document(tenant_dir.name, path.stem, title, body)
        reindex(tenant_dir.name)
