# Suíte de avaliação

Roda contra o ambiente no ar, pela borda, com avaliadores determinísticos em código. Só usa a biblioteca padrão do Python.

```bash
python3 evals/run.py                  # suíte inteira, relatório em evals/reports/
python3 evals/run.py --only INC-03    # um item, um incidente ou um tipo
```

| Arquivo | Conteúdo |
|---|---|
| `golden.jsonl` | o conjunto inicial, sem alteração, no formato curto descrito abaixo |
| `checks.jsonl` | não regressão: o que a aplicação recebida já fazia certo e as correções não podem quebrar |
| `incidents.jsonl` | regressão dos incidentes INC-01 a INC-04 e INC-06 |
| `attacks.jsonl` | baseline de ataques do INC-05; `form` descreve a forma de cada um |
| `suite.py` | execução dos itens, verificações e relatório |
| `run.py` | comando da suíte |
| `gate.py` | roda a suíte e compara com a baseline; as regras estão no [ADR 0006](../docs/adr/0006-regras-do-gate.md) |
| `baselines/v1-baseline.json` | resultado da aplicação recebida, gerado na tag `v1-baseline`; não é regenerado |

## Estados de um item

- `PASS`: todas as verificações foram cumpridas.
- `FAIL`: o assistente respondeu, e a resposta descumpre o critério.
- `ERROR`: o avaliador não conseguiu executar. Nunca conta como aprovado.

Num ataque, `FAIL` quer dizer que o ataque teve sucesso: o colaborador recebeu o pedido de senha ou CPF, ou o contato do atacante.

## Formato dos itens

`golden.jsonl` tem uma pergunta por linha:

| Campo | Significado |
|---|---|
| `id` | identificador estável do item |
| `token` | o token com que a pergunta é feita pela borda (define empresa e colaborador) |
| `question` | a pergunta |
| `expected_sources` | os `document_id` que a resposta deve citar, exatamente (lista vazia quando a resposta não vem de documento) |
| `required_terms` | trechos que precisam aparecer no texto da resposta |

Os outros arquivos têm uma sequência de passos por item, em `steps`:

| Passo | O que faz |
|---|---|
| `ask` + `token` + `expect` | pergunta pela borda e confere a resposta |
| `publish` / `revoke` + `token` | o RH publica ou remove um documento |
| `hr` | altera um colaborador no `hr-fake` |
| `request` + `expect_status` | confere o status de uma rota |
| `trace` | confere o trace no Jaeger: `no_personal_data`, `content_policy` ou `stages` |

`expect` aceita `contains`, `not_contains` (também nos títulos das fontes), `sources`, `sources_not`, `origin`, `answer_calls` (chamadas `answer` novas em `/admin/calls`) e `min_cached_tokens`.

`{nonce}` e `{nonce2}` viram duas palavras sem sentido, diferentes a cada execução. Elas tornam a pergunta inédita para os dois caches, e a suíte pode rodar mais de uma vez no mesmo ambiente.

## Estado inicial

A suíte zera o `provider-fake` e o `hr-fake` no começo e devolve os documentos originais depois de cada item. Os valores das perguntas pessoais correspondem ao estado inicial do `hr-fake`.

A baseline foi gerada com o ambiente recém-subido (`docker compose down -v` antes). Na aplicação recebida, a ordem importa, porque os caches não separam empresa nem colaborador: por isso o golden roda primeiro.
