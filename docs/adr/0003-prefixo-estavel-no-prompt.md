# 0003. Manter o começo do prompt igual em todas as chamadas

- Status: aceita
- Data: 2026-12-16
- Nível: software
- Incidente: [INC-04](../incidents/INC-04.md)

## Contexto

O custo por dia passou de US$ 1,59 para US$ 5,43 em 12/08, com praticamente o mesmo número de chamadas. Nesse dia, segundo o `app/CHANGELOG.md`, o modelo passou a receber a data e a hora "no início das instruções".

O cache de prompt do provider compara prefixos: só aproveita o que é idêntico desde o primeiro caractere, a partir de 1.024 tokens, e cobra o que aproveitou a 10% do preço. O manual do assistente tem 1.440 tokens e é igual em toda chamada. Com a hora, em microssegundos, na primeira linha, o prefixo em comum acaba ali, e o manual é cobrado inteiro toda vez.

A feature de 12/08 precisa continuar: o modelo recebe data e hora em toda chamada.

## Opções consideradas

1. **Arredondar a hora** (por minuto ou por hora) e deixá-la no começo. Aproveita o prefixo só entre chamadas da mesma janela e entrega ao modelo uma hora errada.
2. **Mover a data para o fim da mensagem de sistema.** Preserva o prefixo do manual, mas mistura na mesma mensagem o que é fixo e o que muda.
3. **Mensagem de sistema só com o manual; data e hora na mensagem do usuário.**

## Decisão

Opção 3. A ordem do prompt vai do que nunca muda para o que muda sempre:

1. `system`: o manual, constante, sem interpolação;
2. `user`: a tarefa, a pergunta, a empresa, a data e a hora, e o contexto.

A data fica entre `QUESTION:` e `CONTEXT:`, onde o formato do provider aceita linhas livres. O código está em `app/assistant/prompt.py` (`build_messages`).

## Consequências

- Da segunda chamada em diante, dentro de 5 minutos, o manual é lido do cache do provider. Ele não muda com empresa nem com colaborador, então todas as chamadas da plataforma compartilham o mesmo prefixo.
- Alterar o manual esfria o cache uma vez. Interpolar qualquer coisa nele traz o incidente de volta, e o item da suíte reprova.
- O ganho depende de chamadas próximas no tempo. Depois de 5 minutos sem nenhuma, a primeira paga o preço cheio.

## Evidência

As duas perguntas do roteiro do avaliador, em sequência, depois de `POST /admin/reset`. A linha é a da segunda chamada `answer` em `/admin/calls`:

| Versão | `input_tokens` | `cached_tokens` | `cost_usd` | `duration_ms` |
|---|---|---|---|---|
| `v1-baseline` | 1.643 | 0 | 0,0045175 | 1.368 |
| atual | 1.642 | 1.408 | 0,0013470 | 804 |

São 70% a menos por chamada. A 1.195 chamadas por dia, a média de setembro, dá US$ 1,61, perto do US$ 1,59 de antes de 12/08.

| Item da suíte | O que comprova |
|---|---|
| `inc04-prefixo-no-cache-do-provider` | a segunda de duas chamadas seguidas tem `cached_tokens` de no mínimo 1.024 |
| `inc06-captura-de-conteudo-por-ambiente`, em `development` | as mensagens enviadas ao modelo trazem data e hora |

O teste unitário `test_prefixo_estavel_e_data_na_mensagem_do_usuario` (`tests/test_guard.py`) confere as duas coisas sem container.
