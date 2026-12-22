# 0001. Reaproveitar respostas só dentro do escopo em que foram geradas

- Status: aceita
- Data: 2026-12-16
- Nível: solução
- Incidentes: [INC-01](../incidents/INC-01.md), [INC-02](../incidents/INC-02.md)

## Contexto

Na aplicação recebida, a chave do cache exato é o hash da pergunta, e o cache semântico procura a pergunta mais parecida na tabela inteira. A resposta, porém, depende de mais coisas do que a pergunta:

- da **empresa**: Bruno, da Boreal, recebeu o vale-refeição de R$ 35,00 da Padaria Estrela (INC-01);
- do **colaborador** e do estado dele no sistema de RH: Carlos recebeu o saldo de 18 dias da Ana, e um saldo corrigido no RH continuou saindo com o valor antigo (INC-02).

A restrição é não desligar os caches: eles existem para reduzir custo, e a mesma pergunta sobre política, feita por outro colaborador da mesma empresa, precisa continuar saindo do cache.

## Opções consideradas

1. **Desligar os caches.** Resolve os dois incidentes e devolve o custo que eles evitam.
2. **Pôr empresa e colaborador na chave de tudo.** Isola as pessoas, mas Carlos deixa de aproveitar a resposta sobre política que a Ana já gerou, e o saldo continua desatualizado quando muda no RH.
3. **Escopo por empresa para respostas sobre política; respostas pessoais fora do cache.**
4. **Opção 3 com validade curta (TTL) para as pessoais.** Durante o TTL, o saldo errado continua saindo. Não há TTL aceitável para um número que a pessoa usa para marcar viagem.

## Decisão

Opção 3. Toda leitura e gravação nos dois caches usa um **escopo**, que reúne tudo de que a resposta depende além da pergunta:

```
estrela|base-3|2026-12-16|regras-1a2b3c4d
   │       │        │            └ modelo, prompt e política de conteúdo
   │       │        └ dia: o modelo recebe a data atual, e a resposta pode depender dela
   │       └ versão da base de conhecimento da empresa (ADR 0002)
   └ empresa
```

O escopo entra no hash do cache exato e no `WHERE` do semântico. A condição no `WHERE` vale antes do limite de 0,92: uma pergunta idêntica de outra empresa nem é candidata.

Quando a pergunta é sobre a situação do colaborador (`hr.is_personal`), os caches não são lidos nem gravados. O critério é o mesmo que decide levar os dados do `hr-fake` ao prompt, então uma resposta que usou dado pessoal não tem como chegar ao cache.

O código está em `app/assistant/cache.py` (`current_scope`, `get_exact`, `get_semantic`) e em `app/assistant/main.py` (`lookup` e `ask`).

## Consequências

- Uma empresa nunca lê o cache da outra, e cada uma paga a primeira resposta da sua pergunta.
- Toda pergunta pessoal chama o modelo. É o preço de o saldo estar sempre certo, e o prefixo do prompt em cache (ADR 0003) reduz esse custo.
- Na virada do dia, a primeira ocorrência de cada pergunta chama o modelo de novo. As linhas de dias anteriores ficam na tabela, sem leitura, até a próxima mudança na base da empresa.
- A detecção de pergunta pessoal por palavras-chave continua como foi recebida. Uma pergunta pessoal que ela não reconheça ("Quantos dias de férias tenho?") é respondida pelos documentos, sem dado do `hr-fake`: pode ser pouco útil, mas não vaza nada.
- Quem acrescentar ao prompt algo novo de que a resposta dependa precisa acrescentá-lo ao escopo.

## Evidência

| Item da suíte | O que comprova |
|---|---|
| `inc01-cache-exato-entre-empresas` | a mesma pergunta, palavra por palavra, não cruza empresas |
| `inc01-cache-semantico-entre-empresas` | a pergunta parecida também não |
| `inc02-saldo-de-colega` | Ana recebe 18 dias; Carlos recebe 7 |
| `inc02-saldo-desatualizado` | o saldo alterado no `hr-fake` aparece na pergunta seguinte |
| `cache-outro-colaborador-mesma-empresa` | Carlos recebe do cache a resposta gerada para a Ana, sem nova chamada `answer` |
| `cache-semantico-mesma-empresa` | o cache semântico continua servindo dentro da empresa |

Para ver os escopos gravados:

```bash
docker compose exec postgres psql -U vereda -d vereda -c "SELECT scope, question FROM answer_cache"
```
