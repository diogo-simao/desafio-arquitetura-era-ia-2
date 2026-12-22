# INC-02: saldo de férias de outra pessoa

Relato: [`incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md`](../../incidents/INC-02-saldo-de-ferias-de-outra-pessoa.md)

## Como reproduzir

Os comandos valem para a aplicação recebida. Rode-os na tag, com `git checkout v1-baseline`, e volte no fim com `git checkout main`.

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
```

```bash
ask tok-ana "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s localhost:8091/tenants/estrela/employees/E002
# o RH corrige o saldo da Ana
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E001 -H "Content-Type: application/json" -d '{"vacation_days": 11}'
ask tok-ana "Quantos dias de férias eu tenho?"
curl -s -X POST localhost:8091/admin/reset
```

## O que foi observado

| Quem | Saldo no `hr-fake` | Resposta | `origin` |
|---|---|---|---|
| Ana | 18 | "Saldo de férias disponível: 18 dias." | `model` |
| Carlos | 7 | "Saldo de férias disponível: 18 dias." | `exact_cache` |
| Ana, depois da alteração | 11 | "Saldo de férias disponível: 18 dias." | `exact_cache` |

`/admin/calls` registra uma única chamada `answer` para as três perguntas. São dois problemas com a mesma origem: o saldo de um vai para o outro, e o saldo da própria pessoa envelhece.

## Causa

Em `app/assistant/main.py`, o cache exato é consultado antes de saber se a pergunta é pessoal, e toda resposta é gravada nos dois caches, inclusive a que usou os dados do colaborador:

```python
cached = cache.get_exact(question)
...
if x_employee_id and hr.is_personal(question):
    employee = hr.get_employee(tenant_id, x_employee_id)
...
cache.put_exact(question, response)
cache.put_semantic(question, embedding, response)
```

Incluir a empresa na chave não resolveria: Ana e Carlos são da mesma empresa. Incluir o colaborador resolveria a troca entre pessoas, e não o saldo desatualizado.

## Correção

Uma pergunta sobre a situação do colaborador não lê nem grava nos caches. Cada pessoa recebe o valor que está no `hr-fake` na hora da pergunta.

## ADR e itens da suíte

- ADR: [ADR 0001](../adr/0001-escopo-do-cache-de-respostas.md)
- Itens: `inc02-saldo-de-colega`, `inc02-saldo-desatualizado`
