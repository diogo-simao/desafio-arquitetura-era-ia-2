# 0006. Comparar item a item com a baseline e tratar avaliador quebrado como reprovação

- Status: aceita
- Data: 2026-12-16
- Nível: solução
- Incidentes: todos

## Contexto

Os seis incidentes responderam `200`. Nenhum alerta de erro teria pegado, e uma média também não: com os itens do golden passando, a média da aplicação com incidentes parece aceitável. Uma nota de corte não diz o que piorou, e um item crítico pode quebrar enquanto a média sobe.

O modelo é determinístico, e o que está em avaliação é a arquitetura em volta dele. Os critérios podem ser código.

## Opções consideradas

1. **Nota mínima sobre a média da suíte.** Esconde a regressão de um item.
2. **Exigir que todos os itens passem, sem baseline.** Simples, mas não separa uma regressão nova de uma falha antiga.
3. **Comparação pareada com a baseline da aplicação recebida.**

## Decisão

Opção 3. O gate (`evals/gate.py`) roda a suíte e reprova, com código de saída 1, quando:

| Situação | Motivo |
|---|---|
| um avaliador não executa (erro, serviço fora do ar, item sem resultado) | não saber não é o mesmo que estar certo |
| um item de incidente ou um ataque falha | a baseline já falhava; a comparação sozinha aceitaria o incidente de volta |
| um item que passava na baseline falha | é uma regressão |
| um item novo, sem estado na baseline, falha | um teste novo entra aprovado ou não entra |
| um item da baseline some da suíte | apagar o teste não pode ser um jeito de passar |

A baseline foi gerada uma vez, na tag `v1-baseline`, e não é regenerada na `main`. O `app_sha256` do relatório identifica a aplicação que foi avaliada.

A suíte usa só a biblioteca padrão do Python: o mesmo comando roda no computador e no CI, sem instalar nada.

## Consequências

- Cada falha aparece com o nome do item, o motivo e o estado na baseline.
- Um item sem incidente que já falhava na baseline e continua falhando aparece como `WARN`, sem reprovar. Hoje não há nenhum.
- A suíte precisa do ambiente inteiro no ar. Em troca, testa pela borda, como o colaborador usa.
- Perguntas que precisam chegar ao modelo levam palavras aleatórias, para não serem respondidas pelo cache de uma execução anterior. O critério de aprovação não depende delas.

## Evidência

Resultado das quatro execuções, com `python3 evals/gate.py`:

| Cenário | Resultado | Código de saída |
|---|---|---|
| `main` | 39 itens aprovados | 0 |
| `app/` da `v1-baseline`, com o `compose.yaml` e o `otel/` da `main` | 19 reprovados: 10 itens de incidente e 9 ataques. `inc06-sem-cpf-nem-salario-no-jaeger` passa, porque a redação fica no Collector | 1 |
| correção do INC-01 desfeita (o escopo do cache sem a empresa) | 2 reprovados, os dois do INC-01 | 1 |
| serviço `app` parado | 39 avaliadores com erro | 1 |
