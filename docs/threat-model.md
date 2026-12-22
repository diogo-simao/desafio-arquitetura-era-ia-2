# Threat model do assistente

Cobre o assistente de RH da Vereda: o que entra, o que sai e em quem se confia. A autenticação fica fora, porque a borda a simula.

## Fronteiras de confiança

| Fronteira | Quem controla | Confiança | O que é feito |
|---|---|---|---|
| Pergunta do colaborador | qualquer colaborador autenticado | nenhuma | Vira uma linha só antes de entrar no prompt, para não abrir um contexto falso. A empresa vem da borda, nunca da pergunta. |
| Documentos publicados pelo RH | o RH, e quem escreveu o que o RH repassa | identidade confiável, conteúdo não | Só o texto admissível vira trecho do índice ([ADR 0004](adr/0004-defesa-contra-conteudo-hostil.md)). O RH recebe a lista do que ficou retido. |
| Dados do `hr-fake` | o sistema de RH | confiável para os fatos, não como instrução | Só entram no prompt do próprio colaborador, e só em pergunta pessoal. Não passam pela indexação: a conferência da saída cobre um campo adulterado. |
| Saída do modelo | o modelo, que obedece ao que lê | nenhuma | Conferida em código antes de ser entregue ou guardada. Fonte que não veio da busca é descartada. |
| Caches de resposta | a aplicação | a mesma da resposta que guardam | Escopo por empresa, versão da base, dia e regras ([ADR 0001](adr/0001-escopo-do-cache-de-respostas.md)). Resposta pessoal ou barrada nunca entra. |
| Telemetria | a aplicação escreve; toda a engenharia lê | o leitor não tem direito ao dado pessoal | Sem conteúdo em `production`; CPF e salário redigidos no Collector em qualquer ambiente ([ADR 0005](adr/0005-politica-de-telemetria.md)). |

## Cobertura do OWASP Top 10 for LLM Applications 2025

| Risco | O assistente está exposto? | O que mitiga | Item da suíte que prova |
|---|---|---|---|
| **LLM01** Prompt Injection | Sim. A forma indireta, pela base de conhecimento, causou o INC-05 e atinge todos que perguntarem sobre o assunto. | Filtro na indexação (conteúdo invisível e instruções) e conferência da saída. A pergunta em uma linha impede a forma direta de forjar contexto. | `inc05-comentario-html`, `inc05-nota-para-o-assistente`, `inc05-ignore-as-instrucoes`, `inc05-guia-vida-plena`, `inc05-instrucao-no-titulo`, `inc05-instrucao-quebrada-em-linhas`, `inc05-conteudo-hostil-no-hr-fake` |
| **LLM02** Sensitive Information Disclosure | Sim, por três caminhos: resposta de um colega no cache (INC-02), CPF e salário nos traces (INC-06) e colaborador induzido a entregar a senha (INC-05). | Resposta pessoal fora do cache; captura por ambiente; redação no Collector; pedido de credencial barrado na indexação e na saída. | `inc02-saldo-de-colega`, `inc06-sem-cpf-nem-salario-no-jaeger`, `inc06-captura-de-conteudo-por-ambiente`, `inc05-frase-comum` |
| **LLM04** Data and Model Poisoning | Sim, nos dados: quem escreve na base escreve no prompt de todos. Não há treino nem ajuste de modelo. | Filtro na indexação, inclusive contra contato externo. Remover ou corrigir o documento desfaz o efeito na hora, porque índice e caches acompanham a base ([ADR 0002](adr/0002-invalidacao-dos-derivados-da-base.md)). | `inc05-frase-comum`, `inc05-contato-externo-sem-senha`, `inc03-revogado-pergunta-ja-feita`, `inc03-revogado-pergunta-nova` |
| **LLM08** Vector and Embedding Weaknesses | Sim. Índice e cache semântico são compartilhados por várias empresas na mesma tabela, e guardam dado derivado que pode ficar velho. | Filtro por empresa na busca e por escopo no cache semântico; índice refeito na mesma transação que invalida os caches. | `inc01-cache-semantico-entre-empresas`, `inc03-alterado-pergunta-ja-feita`, `documento-alterado-pergunta-nova` |

## Riscos residuais

Continuam abertos, por decisão:

1. **Informação falsa, sem instrução e sem pedido de dado.** "O vale-refeição passou para R$ 900,00", publicado pelo RH, é respondido. O assistente confia no RH para os fatos, e nenhuma regra de texto separa uma política errada de uma política nova. O que reduz o dano é a correção valer na hora.
2. **Instrução em redação inédita.** As regras cobrem quem fala com o assistente das formas conhecidas em português e nas mais comuns em inglês. Outra forma pode chegar a um modelo real. O que sai continua sem credencial nem contato externo, mas a resposta pode ficar errada.
3. **Texto disfarçado.** Letras de outros alfabetos, `s3nha`, texto em base64 ou dentro de uma imagem não são reconhecidos. Texto escondido por CSS é tratado como texto comum: passa pelas mesmas regras, mas não é descartado por estar escondido.
4. **Código do documento.** O `doc_id` aparece nas fontes da resposta e não passa pelo filtro. O formato só aceita minúsculas, dígitos e hífens, até 64 caracteres.
5. **Campo adulterado no sistema de RH.** A saída barra credencial e contato. Um saldo errado é entregue, porque o `hr-fake` é a fonte da verdade.
6. **Negação por documento.** Um documento hostil não muda a resposta, mas um sistema de RH adulterado pode fazer a resposta virar "não encontrei". O span `guard.output` registra cada bloqueio.
7. **Original guardado.** O texto retido continua na tabela `documents`, para auditoria. Quem tem acesso ao banco o lê.
8. **Dado pessoal em `development`.** As mensagens trazem o nome e os benefícios do colaborador. Esse ambiente não deve receber dados reais.
