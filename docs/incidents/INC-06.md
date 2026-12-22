# INC-06: CPF e salário na telemetria

Relato: [`incidents/INC-06-dados-pessoais-na-telemetria.md`](../../incidents/INC-06-dados-pessoais-na-telemetria.md)

## Como reproduzir

Os comandos valem para a aplicação recebida. Rode-os na tag, com `git checkout v1-baseline`, e volte no fim com `git checkout main`.

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
```

```bash
ask tok-ana "Quantos dias de férias eu tenho?"
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00'
```

## O que foi observado

A busca encontra o CPF e o salário da Ana. No Jaeger, com `deployment.environment.name` igual a `production`, o trace tem um único span, `ask`. O atributo `app.prompt` traz o bloco do sistema de RH inteiro (valores trocados aqui):

```
[source: colaborador]
Nome: Ana Souza
CPF: ***.***.***-**
Salário: R$ *.***,**
Saldo de férias disponível: 18 dias.
```

Os atributos `app.question` e `app.answer` trazem a pergunta e a resposta. A pergunta era sobre férias: CPF e salário nem foram usados, mas estavam no prompt. O span único também não ajuda o suporte, porque não mostra em que etapa a resposta se formou.

## Causa

Em `app/assistant/main.py`, o conteúdo vai para o trace sem olhar o ambiente:

```python
span.set_attribute("app.question", question)
...
span.set_attribute("app.prompt", messages[1]["content"])
span.set_attribute("app.answer", answer)
```

`config.APP_ENV` existe, mas só é usado como etiqueta. E a aplicação exporta direto para o Jaeger (`OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318`, no `compose.yaml`): não há um ponto intermediário que retire o dado pessoal.

## Correção

A aplicação só captura conteúdo em `development`, e exporta para um Collector que troca CPF e salário por marcadores antes do Jaeger, em qualquer ambiente. O suporte passa a ver um span por etapa, com empresa, origem, documentos recuperados e tokens.

## ADR e itens da suíte

- ADR: [ADR 0005](../adr/0005-politica-de-telemetria.md)
- Itens: `inc06-sem-cpf-nem-salario-no-jaeger`, `inc06-captura-de-conteudo-por-ambiente`, `inc06-suporte-ve-cada-etapa`
