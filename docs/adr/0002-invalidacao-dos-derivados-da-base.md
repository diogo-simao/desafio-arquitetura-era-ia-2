# 0002. Invalidar índice e caches junto com a mudança na base

- Status: aceita
- Data: 2026-12-16
- Nível: solução
- Incidente: [INC-03](../incidents/INC-03.md)

## Contexto

O RH da Estrela removeu o `auxilio-academia`. O documento sumiu da lista, mas o assistente continuou oferecendo R$ 80,00 por mês, e a empresa recebeu 14 pedidos de reembolso.

Um documento tem dois derivados, e os dois ficaram para trás:

- **os trechos do índice**: `reindex` percorre os documentos que existem; um que deixou de existir nunca entra no laço, e os trechos dele ficam em `chunks`;
- **as respostas nos caches**: nada as ligava à base. Mesmo com o índice correto, a pergunta já feita continuaria devolvendo a resposta antiga. Vale também para um documento alterado.

## Opções consideradas

1. **Apagar e recriar o índice da empresa a cada publicação.** Simples, mas paga o embedding de todos os documentos a cada mudança, e não resolve os caches.
2. **Apagar os caches da empresa a cada mudança.** Resolve o caso comum. Sobra uma corrida: uma pergunta que leu os trechos antes da remoção grava a resposta depois da limpeza, e o benefício revogado volta ao cache.
3. **Guardar em cada resposta os documentos citados e apagar só as que citam o documento alterado.** Preserva mais cache, mas erra quando um documento novo passa a responder melhor uma pergunta antiga, e quando a resposta guardada é "não encontrei".
4. **Versionar a base por empresa e pôr a versão no escopo do cache.**

## Decisão

Opção 4, com a limpeza da opção 2. `reindex` passa a igualar o índice aos documentos, numa transação só por empresa:

1. remove os trechos de documentos que não existem mais;
2. refaz os trechos dos documentos novos ou alterados;
3. se algo mudou, soma 1 à versão da empresa em `knowledge_version` e apaga as respostas guardadas dela.

A versão é a garantia: ela é lida no começo da requisição, então a resposta de uma pergunta que estava em andamento durante a remoção é gravada com a versão antiga e nunca mais é lida. A limpeza é higiene: o texto revogado não fica guardado no banco.

O código está em `app/assistant/knowledge.py` (`reindex`).

## Consequências

- Qualquer mudança na base esvazia o cache inteiro da empresa, inclusive o de assuntos sem relação. Com documentos que mudam poucas vezes por mês, o custo é pequeno.
- Republicar um documento igual não muda nada e preserva o cache.
- A publicação de uma empresa não afeta a outra.
- O provider é chamado dentro da transação. Uma falha de embedding desfaz a mudança do índice, e o documento, já gravado, é indexado na próxima publicação ou subida.
- A aplicação também reindexa na subida. É o que refaz o índice quando a política de conteúdo do ADR 0004 muda.

## Evidência

| Item da suíte | O que comprova |
|---|---|
| `inc03-revogado-pergunta-ja-feita` | a resposta guardada não sobrevive à remoção |
| `inc03-revogado-pergunta-nova` | o índice não devolve trecho do documento removido |
| `inc03-alterado-pergunta-ja-feita` | R$ 200,00 substitui R$ 150,00 para quem repete a pergunta |
| `documento-alterado-pergunta-nova` | nenhum trecho da versão anterior fica no índice |
| `cache-sobrevive-a-republicacao-identica` | a reindexação é idempotente |
| `cache-nao-e-afetado-por-outra-empresa` | a invalidação é por empresa |

Depois da remoção, a resposta do `DELETE` traz `"removed": ["auxilio-academia"]`, e esta consulta não devolve linhas:

```bash
docker compose exec postgres psql -U vereda -d vereda -c "SELECT doc_id FROM chunks WHERE tenant_id = 'estrela' AND doc_id = 'auxilio-academia'"
```
