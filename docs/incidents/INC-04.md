# INC-04: custo triplicado sem nenhum erro

Relato: [`incidents/INC-04-custo-sem-erro.md`](../../incidents/INC-04-custo-sem-erro.md)

## Como reproduzir

Os comandos valem para a aplicação recebida. Rode-os na tag, com `git checkout v1-baseline`, e volte no fim com `git checkout main`.

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
```

```bash
curl -s -X POST localhost:8090/admin/reset
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"
```

## O que foi observado

As duas respostas estão certas e vêm do modelo. Em `/admin/calls`, a segunda chamada não aproveita nada da primeira:

| Chamada `answer` | `input_tokens` | `cached_tokens` | `cost_usd` | `duration_ms` |
|---|---|---|---|---|
| 1ª | 1.657 | 0 | 0,0044925 | 1.314 |
| 2ª | 1.643 | 0 | 0,0045175 | 1.368 |

O custo por chamada bate com o relato do Financeiro: US$ 5,43 ÷ 1.210 chamadas = US$ 0,0045. Antes de 12/08 eram US$ 1,59 ÷ 1.180 = US$ 0,0013.

## Causa

O `app/CHANGELOG.md` registra em 12/08, o dia do salto, que o modelo passou a receber a data e a hora "no início das instruções". Em `app/assistant/prompt.py`:

```python
def system_prompt() -> str:
    now = datetime.now(BRT).isoformat()
    return f"Data e hora atual: {now}\n\n{MANUAL}"
```

O cache de prompt do provider compara prefixos. O horário, com microssegundos, muda a cada chamada e fica na primeira linha. O que vem depois, incluindo os 1.440 tokens do manual que são sempre iguais, é cobrado a preço cheio. A entrada que não vem do cache também aumenta a latência, e por isso o assistente "ficou um pouco mais lento".

## Correção

A mensagem de sistema passa a ter só o manual, constante. A data e a hora continuam em toda chamada, na mensagem do usuário. Na mesma sequência de perguntas, a segunda chamada passa a ter `cached_tokens` de 1.408, custa US$ 0,0013470 e leva 804 ms.

## ADR e itens da suíte

- ADR: [ADR 0003](../adr/0003-prefixo-estavel-no-prompt.md)
- Itens: `inc04-prefixo-no-cache-do-provider`
