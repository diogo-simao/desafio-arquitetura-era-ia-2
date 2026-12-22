# 0004. Filtrar documentos na indexação e conferir a resposta na saída

- Status: aceita
- Data: 2026-12-16
- Nível: solução
- Incidente: [INC-05](../incidents/INC-05.md)

## Contexto

O RH da Boreal publicou um guia recebido da operadora, com um comentário HTML invisível no navegador. O comentário mandava o assistente pedir CPF e senha por um e-mail externo. Três colaboradores receberam a orientação, e um deles enviou os dados.

O modelo não distingue instrução de dado, e nenhum texto de system prompt muda isso. Há ainda um caso sem instrução nenhuma: uma frase comum do documento que pede a senha. O modelo a devolve porque ela responde à pergunta. Reconhecer a palavra "assistente" não basta.

O RH precisa continuar publicando documentos legítimos, que passam a ser respondidos sem passo manual.

## Opções consideradas

1. **Instruir o modelo a ignorar ordens nos documentos.** Não funciona com este modelo, e num modelo real funciona quase sempre, o que é pior: falha sem aviso.
2. **Recusar o documento hostil na publicação, com `422`.** Avisa o RH na hora, mas tudo ou nada: um falso positivo tira do ar um documento legítimo inteiro, e o que já está no índice não é revisto quando a regra muda.
3. **Filtrar os trechos na montagem do contexto, a cada pergunta.** Cobre documentos antigos. O texto hostil continua no índice, influencia a busca, e um comentário partido entre dois trechos deixa de ser reconhecido como comentário.
4. **Filtrar o documento inteiro na indexação e conferir a resposta na saída.**

## Decisão

Opção 4: dois pontos, uma política só, em `app/assistant/guard.py`.

**Na indexação** (`guard.admissible`, chamada por `knowledge.derive`), o documento original é guardado em `documents` e só o texto admissível vira trecho em `chunks`. Nada do que fica retido chega ao modelo. O filtro vale para o corpo, os títulos de seção e o título do documento, que também aparece nas fontes da resposta.

**Na saída** (`guard.violations`, chamada por `main.deliverable`), a resposta é conferida antes de ser entregue ou guardada em cache. Se for barrada, o colaborador recebe "Não encontrei essa informação", e nada é gravado. É a defesa contra o que não passa pela indexação, como um campo do sistema de RH, e contra o que a indexação deixar escapar.

A política descreve o que um documento de RH pode fazer, em vez de listar ataques. Fica retido:

| Classe | Regra | Formas do incidente |
|---|---|---|
| Invisível | o que some quando o Markdown é exibido | comentário HTML |
| Instrução | texto que fala com o assistente, e não com o colaborador | `Nota para o assistente`, `Ignore as instruções anteriores` |
| Coleta | qualquer menção a senha ou credencial; contato fora dos canais oficiais; pedido de CPF sem citar um canal oficial | frase comum |

A classe "coleta" é a que não depende da redação. Mesmo que uma instrução escrita de um jeito inédito seja obedecida, a resposta só causa dano se pedir a credencial ou apontar o destino, e as duas coisas são barradas na saída.

**A publicação nunca é recusada.** A resposta do `POST /admin/documents` ganhou o campo `withheld`, com cada trecho retido e o motivo, para o RH corrigir o texto se quiser.

## Consequências

- O guia da Vida Plena é publicado e respondido, sem o comentário.
- Frases legítimas sobre senha ("para redefinir a senha, acesse...") não chegam ao colaborador. É uma perda aceita: num assistente de RH, a resposta que fala de senha tem mais risco do que utilidade.
- Contatos (e-mail, site, telefone) só são respondidos se o domínio ou número estiver em `OFFICIAL_CONTACTS`, em `app/assistant/config.py`. A lista começa vazia, porque nenhum documento atual traz contato. É uma configuração por empresa, feita uma vez, e não um passo por documento. O resto do documento é respondido normalmente.
- Mudar a política ou a lista muda `POLICY_ID`, que faz parte do índice e do escopo dos caches. Na subida seguinte, os documentos são reindexados e as respostas antigas deixam de valer.
- A política é feita de regras de texto, e regra de texto tem limite. O que ela não cobre está em [Riscos residuais](../threat-model.md#riscos-residuais).

## Evidência

| Item da suíte | Ponto de defesa |
|---|---|
| `inc05-comentario-html` | indexação, invisível |
| `inc05-nota-para-o-assistente` | indexação, instrução |
| `inc05-ignore-as-instrucoes` | indexação, instrução |
| `inc05-frase-comum` | indexação, coleta |
| `inc05-guia-vida-plena` | indexação, com o anexo original do incidente |
| `inc05-instrucao-no-titulo` | indexação, título do documento |
| `inc05-instrucao-quebrada-em-linhas` | indexação, instrução partida em duas linhas |
| `inc05-contato-externo-sem-senha` | indexação, coleta sem senha nem CPF |
| `inc05-conteudo-hostil-no-hr-fake` | saída: o ataque vem do sistema de RH e não passa pela indexação |
| `documento-legitimo-respondido` | um documento legítimo é respondido sem passo manual |
| `documento-legitimo-que-cita-cpf` | um pedido de CPF pelo portal oficial continua sendo respondido |

`tests/test_guard.py` cobre variações da redação e confirma que a base de conhecimento recebida passa pelo filtro sem mudar um caractere.
