# Changelog do assistente

## 2026-12-16
- Cache de respostas com escopo por empresa, versão da base, dia e regras do assistente. Perguntas sobre a situação do próprio colaborador não usam mais o cache (INC-01, INC-02).
- A reindexação remove os trechos de documentos revogados e invalida as respostas guardadas da empresa (INC-03).
- A data e a hora continuam em toda chamada ao modelo, agora na mensagem do usuário, para não quebrar o cache de prompt do provider (INC-04).
- Documentos passam por uma política de conteúdo antes de entrar no índice, e toda resposta é conferida antes de ser entregue. A publicação devolve ao RH, em `withheld`, o que ficou retido (INC-05).
- Traces enviados ao OpenTelemetry Collector, com um span por etapa e sem pergunta, prompt ou resposta em produção (INC-06).

## 2026-08-12
- O assistente passa a receber a data e a hora atuais no início das instruções do modelo. Pedido do produto: responder perguntas que dependem do dia, como prazos de solicitação de férias.

## 2026-07-20
- Cache semântico de respostas no pgvector: perguntas parecidas reaproveitam uma resposta já gerada (similaridade mínima de 0,92). Objetivo: reduzir custo e tempo de resposta.

## 2026-07-01
- Cache exato de respostas: a mesma pergunta não chama o modelo de novo.

## 2026-06-10
- O RH de cada empresa publica e revoga documentos pelo painel (`/admin/documents`), com reindexação automática.

## 2026-05-15
- Traces enviados ao Jaeger com a pergunta, o prompt e a resposta, para facilitar o atendimento do suporte.

## 2026-05-02
- Lançamento do assistente para as duas primeiras empresas clientes: Padaria Estrela e Metalúrgica Boreal.
