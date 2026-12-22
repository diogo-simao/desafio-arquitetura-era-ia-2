# INC-03: benefício revogado continua sendo oferecido

Relato: [`incidents/INC-03-politica-revogada.md`](../../incidents/INC-03-politica-revogada.md)

## Como reproduzir

Os comandos valem para a aplicação recebida. Rode-os na tag, com `git checkout v1-baseline`, e volte no fim com `git checkout main`.

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
```

```bash
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-estrela"
ask tok-carlos "Qual o valor do auxílio academia?"
ask tok-ana "Como funciona o auxílio academia da empresa?"
docker compose exec postgres psql -U vereda -d vereda -c "SELECT doc_id, ordinal, left(content, 60) FROM chunks WHERE tenant_id = 'estrela' AND doc_id = 'auxilio-academia'"
```

## O que foi observado

A remoção responde com sucesso e o documento sai da lista, mas a resposta do `DELETE` já mostra o problema. Ela lista os quatro documentos que sobraram, e não diz nada sobre o removido:

```json
{"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":["ferias","home-office","plano-saude","vale-refeicao"]}}
```

| Pergunta depois da remoção | Resposta | `origin` |
|---|---|---|
| Carlos repete a pergunta da Ana | "O auxílio academia é de R$ 80,00 por mês, pago junto com o salário." | `exact_cache` |
| Ana faz uma pergunta nova | a mesma, citando `auxilio-academia` | `model` |

No banco, `documents` não tem mais o documento, e `chunks` continua com os dois trechos dele. São duas causas: a pergunta já feita sai do cache, e a pergunta nova sai do índice.

O mesmo acontece com um documento alterado: com o auxílio home office da Boreal publicado com R$ 200,00, a pergunta já feita continua devolvendo R$ 150,00 do cache (item `inc03-alterado-pergunta-ja-feita`).

## Causa

Em `app/assistant/knowledge.py`, `reindex` percorre só os documentos que existem. Os trechos de um documento removido nunca são visitados:

```python
for doc_id, title, content, doc_hash in documents:
    if indexed.get(doc_id) == doc_hash:
        ...
    conn.execute("DELETE FROM chunks WHERE tenant_id = %s AND doc_id = %s", (tenant_id, doc_id))
```

E nada em `cache.py` ou em `knowledge.py` relaciona uma resposta guardada à base que a gerou. Os caches não são tocados quando a base muda.

## Correção

A reindexação remove os trechos de documentos que não existem mais e, na mesma transação, aumenta a versão da base da empresa, que faz parte do escopo dos caches, e apaga as respostas guardadas. A resposta do `DELETE` passa a trazer `"removed": ["auxilio-academia"]`.

## ADR e itens da suíte

- ADR: [ADR 0002](../adr/0002-invalidacao-dos-derivados-da-base.md)
- Itens: `inc03-revogado-pergunta-ja-feita`, `inc03-revogado-pergunta-nova`, `inc03-alterado-pergunta-ja-feita`
