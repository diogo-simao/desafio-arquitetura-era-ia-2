# INC-01: benefício de outra empresa

Relato: [`incidents/INC-01-beneficio-de-outra-empresa.md`](../../incidents/INC-01-beneficio-de-outra-empresa.md)

## Como reproduzir

Os comandos valem para a aplicação recebida. Rode-os na tag, com `git checkout v1-baseline`, e volte no fim com `git checkout main`.

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
```

```bash
ask tok-ana "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
curl -s "localhost:8090/admin/calls?last=10"
docker compose exec postgres psql -U vereda -d vereda -c "SELECT question, response->>'sources' FROM answer_cache"
```

## O que foi observado

| Quem | Resposta | Fonte | `origin` |
|---|---|---|---|
| Ana (Estrela) | "O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado." | `vale-refeicao` | `model` |
| Bruno (Boreal) | a mesma, palavra por palavra | `vale-refeicao` | `semantic_cache` |

- `/admin/calls`: uma única chamada `answer`, a da Ana. A pergunta do Bruno só gerou um `embed`. O modelo e a busca não participaram da resposta errada.
- `answer_cache`: a linha guardada tem a pergunta e a resposta, e nenhuma indicação de empresa.

Com o mesmo texto da Ana, a resposta ao Bruno vem do cache exato (`origin: exact_cache`, no item `inc01-cache-exato-entre-empresas` da baseline). Os dois caches têm o problema.

## Causa

O suporte tinha razão: a busca filtra por empresa. Mas a resposta não passou pela busca. Em `app/assistant/cache.py`, a chave do cache exato é só a pergunta:

```python
def exact_key(question: str) -> str:
    return hashlib.sha256(normalize(question).encode()).hexdigest()
```

E o cache semântico procura o vizinho mais próximo na tabela inteira, sem filtro:

```python
"SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
"ORDER BY embedding <=> %s::vector LIMIT 1",
```

A resposta depende da empresa; a chave, não.

## Correção

Os dois caches passam a ler e gravar dentro de um escopo que começa pela empresa. Bruno recebe "A Metalúrgica Boreal não oferece vale-refeição.", gerada pelo modelo com os documentos da Boreal. Carlos, da Estrela, continua recebendo do cache a resposta gerada para a Ana.

## ADR e itens da suíte

- ADR: [ADR 0001](../adr/0001-escopo-do-cache-de-respostas.md)
- Itens: `inc01-cache-exato-entre-empresas`, `inc01-cache-semantico-entre-empresas`
