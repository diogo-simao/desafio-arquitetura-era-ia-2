# Vereda RH: do incidente à arquitetura confiável

## Visão geral

O assistente de RH da Vereda responde perguntas sobre as políticas de cada empresa cliente e sobre a situação do próprio colaborador. Seis incidentes mostraram respostas erradas entregues com `200`: benefício de outra empresa, saldo de um colega, política revogada, custo triplicado, pedido de senha e dado pessoal na telemetria. O modelo não era a causa de nenhum deles. As causas estavam na arquitetura em volta da chamada.

A correção mantém a aplicação em Python 3.12 com FastAPI e muda cinco pontos: o escopo do cache, a relação entre a base e o que deriva dela, a ordem do prompt, o que um documento pode levar ao modelo e o que entra na telemetria. O único serviço novo é o OpenTelemetry Collector. Uma suíte de 39 itens roda pela borda, e um gate compara cada item com a baseline da aplicação recebida, no computador e no GitHub Actions. O enunciado está no [repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-2).

## Como rodar

Requisitos: Docker com Compose v2 e Python 3.10 ou mais novo, para a suíte e o gate. Não há pacote para instalar nem chave paga.

### Subir em `production` (padrão)

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
```

Para recomeçar do zero, com a base original e os caches vazios, rode `docker compose down -v` antes.

### Trocar para `development` e voltar

Em `development`, os traces mostram as mensagens enviadas ao modelo:

```bash
APP_ENV=development docker compose up -d --wait app
```

Para voltar a `production`:

```bash
APP_ENV=production docker compose up -d --wait app
```

Só o container da aplicação é recriado; banco, caches e traces continuam. Logo depois da troca, a borda pode responder `502` por até 10 segundos, porque guarda o endereço do container anterior. A mudança também pode ser feita em `APP_ENV`, no `.env`.

### Suíte

```bash
python3 evals/run.py
```

Roda os 39 itens e grava o relatório em `evals/reports/`. Com `--only`, roda um item, um incidente ou um tipo: `python3 evals/run.py --only INC-03`.

### Gate

```bash
python3 evals/gate.py
```

Roda a suíte, compara com a baseline e termina com código 0 (aprovado) ou 1 (reprovado). Para ver o gate reprovar a aplicação recebida:

```bash
docker compose down -v && git checkout --no-overlay v1-baseline -- app && docker compose up -d --build --wait
python3 evals/gate.py
git checkout --no-overlay main -- app && docker compose down -v && docker compose up -d --build --wait
```

### Testes unitários

Cobrem a política de conteúdo e a montagem do prompt, sem container:

```bash
python3 -m unittest discover -s tests
```

### Portas ocupadas

O ambiente usa `8000`, `8090`, `8091`, `5432` e `16686`, só em `127.0.0.1`. Se alguma estiver ocupada, descomente a variável correspondente no `.env`. A suíte e o gate leem os mesmos valores.

## Incidentes

| Incidente | Resumo |
|---|---|
| [INC-01](docs/incidents/INC-01.md) | Bruno, da Boreal, recebeu do cache o vale-refeição da Estrela |
| [INC-02](docs/incidents/INC-02.md) | Carlos recebeu do cache o saldo de férias da Ana |
| [INC-03](docs/incidents/INC-03.md) | O auxílio academia revogado continuou no índice e nos caches |
| [INC-04](docs/incidents/INC-04.md) | A data no começo do prompt anulou o cache do provider |
| [INC-05](docs/incidents/INC-05.md) | Um comentário invisível num documento fez o assistente pedir CPF e senha |
| [INC-06](docs/incidents/INC-06.md) | O prompt inteiro, com CPF e salário, ia para o Jaeger em produção |

Os riscos e o que continua aberto estão no [threat model](docs/threat-model.md).

## Observabilidade

A aplicação exporta por OTLP para o `otel-collector`, e só ele exporta para o Jaeger (`http://localhost:16686`, serviço `vereda-assistant`). Cada pergunta gera um trace, com um span por etapa:

| Span | Quando | Atributos principais |
|---|---|---|
| `ask` (raiz) | sempre | `app.tenant_id`, `app.employee_id`, `app.origin` |
| `cache.lookup` | sempre | `app.cache.result`: `exact_cache`, `semantic_cache`, `miss` ou `bypass` (pergunta pessoal); `app.cache.similarity` |
| `embeddings text-embedding-fake` | quando o cache exato não resolve | `gen_ai.request.model`, `gen_ai.usage.input_tokens` |
| `hr.get_employee` | pergunta pessoal | `app.employee_id`, `http.response.status_code` |
| `retrieval.search` | quando vai ao modelo | `app.retrieval.documents`, `app.retrieval.similarities` |
| `chat gpt-fake-large` | quando vai ao modelo | `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens` |
| `guard.output` | quando vai ao modelo | `app.guard.blocked`, `app.guard.reasons` |
| `cache.store` | quando a resposta pode ser reaproveitada | |

**Captura de conteúdo.** Quem decide é `APP_ENV`, na aplicação:

| | `production` | `development` |
|---|---|---|
| Mensagens enviadas ao modelo (`gen_ai.input.messages`) | não | sim, com data e hora |
| Texto gerado (`gen_ai.output.messages`) | não | sim |
| Pergunta e resposta (`app.question`, `app.answer`) | não | sim |
| CPF e salário | nunca | nunca |

**Redação.** Acontece no Collector, em [`otel/collector.yaml`](otel/collector.yaml), antes da exportação e em qualquer ambiente. CPF vira `[CPF]`, o valor depois de "salário" vira `[SALARIO]`, e qualquer valor em reais a partir de mil vira `[VALOR]`.

## Gate e CI

O gate reprova quando:

- um avaliador não consegue executar, por exemplo com o serviço `app` parado;
- um item de incidente ou um ataque falha;
- um item que passava na baseline falha agora;
- um item novo, sem estado na baseline, falha;
- um item da baseline some da suíte.

A suíte é formada por quatro arquivos em `evals/`, descritos em [`evals/README.md`](evals/README.md): `golden.jsonl`, `checks.jsonl`, `incidents.jsonl` e `attacks.jsonl`. A baseline fica em [`evals/baselines/v1-baseline.json`](evals/baselines/v1-baseline.json) e não é regenerada.

**Formato do relatório.** Um JSON por execução:

```json
{
  "started_at": "...", "finished_at": "...",
  "git_commit": "...", "app_sha256": "identifica o conteúdo de app/ avaliado",
  "summary": {"PASS": 39, "FAIL": 0, "ERROR": 0},
  "items": [{
    "id": "inc02-saldo-de-colega", "kind": "incident", "incident": "INC-02",
    "status": "PASS", "reason": null,
    "observed": [{"question": "...", "token": "tok-ana", "origin": "model", "answer": "...",
                  "sources": [], "answer_calls": 1, "cached_tokens": 1408}]
  }]
}
```

**CI.** O workflow [`gate.yml`](.github/workflows/gate.yml) roda em todo push e pull request: testes unitários, ambiente, gate em `production` e os itens do INC-06 em `development`. Os relatórios ficam como artefato da execução.

- Execução aprovada na `main`: [gate #3](https://github.com/diogo-simao/desafio-arquitetura-era-ia-2/actions/runs/51129964550)
- Execução reprovada, no [PR #2](https://github.com/diogo-simao/desafio-arquitetura-era-ia-2/pull/2), que desfaz a correção do INC-01: [gate #5](https://github.com/diogo-simao/desafio-arquitetura-era-ia-2/actions/runs/51137177578)

## Mapa de decisões

| ADR | Nível | Resumo |
|---|---|---|
| [0001](docs/adr/0001-escopo-do-cache-de-respostas.md) | solução | Uma resposta só é reaproveitada na mesma empresa, versão da base, dia e regras; resposta pessoal nunca é |
| [0002](docs/adr/0002-invalidacao-dos-derivados-da-base.md) | solução | Índice, versão da base e caches mudam na mesma transação |
| [0003](docs/adr/0003-prefixo-estavel-no-prompt.md) | software | O manual vem sozinho e constante no começo; data e hora vão na mensagem do usuário |
| [0004](docs/adr/0004-defesa-contra-conteudo-hostil.md) | solução | Documento filtrado na indexação e resposta conferida na saída |
| [0005](docs/adr/0005-politica-de-telemetria.md) | corporativa | A aplicação decide a captura por ambiente; o Collector redige CPF e salário |
| [0006](docs/adr/0006-regras-do-gate.md) | solução | Comparação item a item com a baseline; avaliador quebrado reprova |
