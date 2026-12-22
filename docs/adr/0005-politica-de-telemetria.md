# 0005. Decidir a captura na aplicação e redigir dado pessoal no Collector

- Status: aceita
- Data: 2026-12-16
- Nível: corporativa
- Incidente: [INC-06](../incidents/INC-06.md)

## Contexto

Uma auditoria achou CPF e salário de colaboradores nos traces de produção. Todo o time de engenharia tem acesso ao Jaeger, e os traces ficam guardados por semanas. O span único da aplicação recebida grava a pergunta, o prompt inteiro e a resposta, em qualquer ambiente, e a aplicação exporta direto para o Jaeger.

O suporte precisa investigar reclamações. O DPO precisa que o dado pessoal não se espalhe. As duas coisas precisam valer ao mesmo tempo.

## Opções consideradas

1. **Tirar o conteúdo dos traces em qualquer ambiente.** Atende o DPO e deixa o suporte sem ver o que o modelo recebeu.
2. **Redigir só na aplicação.** Protege enquanto todo ponto de captura lembrar de redigir. O próximo serviço, ou o próximo atributo, começa desprotegido.
3. **Redigir só no Collector.** O conteúdo sem CPF nem salário (a pergunta, o nome, os benefícios) continuaria em produção.
4. **A aplicação decide o que captura, por ambiente; o Collector redige tudo o que passa por ele.**

## Decisão

Opção 4. São duas barreiras com papéis diferentes:

**Na aplicação**, uma configuração só: `APP_ENV`. Com `development`, a pergunta, as mensagens enviadas ao modelo e a resposta entram no trace. Com qualquer outro valor, nenhum conteúdo entra. Todo conteúdo passa por `telemetry.record_content`, e um erro registra só o tipo da exceção, porque a mensagem pode carregar conteúdo.

**No Collector** (`otel/collector.yaml`), CPF e salário são trocados por `[CPF]`, `[SALARIO]` e `[VALOR]` em todos os atributos de spans e de eventos, em qualquer ambiente. A aplicação só conhece o endereço do Collector, e só ele exporta para o Jaeger. Se uma regra de redação falhar, o lote é descartado em vez de exportado (`error_mode: propagate`).

Em produção, o suporte investiga pela estrutura: um span por etapa, com a empresa, o colaborador (pelo código), a origem da resposta, o resultado do cache, os documentos recuperados, os tokens e o que a política de conteúdo barrou. Para ver as mensagens, reproduz o caso em `development`.

A decisão é corporativa porque vale para qualquer sistema da plataforma que exporte telemetria: o Collector é o ponto comum, e a regra não depende desta aplicação.

## Consequências

- Os cinco incidentes de resposta errada podem ser diagnosticados em produção sem conteúdo: origem, cache, documentos e tokens apontam a etapa.
- Em `development`, qualquer valor em reais a partir de mil aparece como `[VALOR]`, mesmo quando não é salário. É um falso positivo aceito: o Collector não tem como saber de quem é o número.
- O nome do colaborador aparece nas mensagens em `development`. O requisito cobre CPF e salário; esse ambiente não deve receber dados reais.
- O Collector é mais um componente no ar. Se ele cair, a aplicação continua respondendo e os traces do período se perdem.
- Um formato de dado pessoal que as expressões não preveem (um CPF por extenso, por exemplo) passa. Em produção a primeira barreira cobre esse caso, porque não há conteúdo.

## Evidência

| Item da suíte | O que comprova |
|---|---|
| `inc06-sem-cpf-nem-salario-no-jaeger` | nenhum trace tem CPF ou salário dos colaboradores do `hr-fake` |
| `inc06-captura-de-conteudo-por-ambiente` | em `production`, sem pergunta, prompt ou resposta; em `development`, com as mensagens, a data e a hora |
| `inc06-suporte-ve-cada-etapa` | um span por etapa, com empresa, origem e atributos GenAI |

O CI roda os três itens nos dois ambientes. Como a redação fica fora de `app/`, `inc06-sem-cpf-nem-salario-no-jaeger` passa mesmo com o `app/` da `v1-baseline`: o Collector protege uma aplicação que captura demais.
