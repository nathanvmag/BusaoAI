# Second brain

Planejamento do time para o Builders Day Rio (28/11/2026), trilha Prefeitura do Rio: Monitor Inteligente da Mobilidade.

Tudo aqui foi escrito no dia do evento. São documentos de decisão, não código.

## Documentos

| Arquivo | O que responde |
| --- | --- |
| [plano-ate-17h.md](plano-ate-17h.md) | **O plano em vigor:** o que falta, quem faz o quê e os marcos até as 17h |
| [estado-atual.md](estado-atual.md) | O que já está pronto, o que falta e quem está em qual branch |
| [regras-do-hackathon.md](regras-do-hackathon.md) | O que é obrigatório, o que desclassifica, prazos e como a nota é calculada |
| [api-e-dados.md](api-e-dados.md) | Como os dados são tratados, quais tabelas existem e quais rotas a API expõe |
| [agente.md](agente.md) | Os dois agentes (investigador e passageiro), as ferramentas, onde o humano entra e como é medido |
| [validacao.md](validacao.md) | Como a previsão e a API foram validadas, os números e os limites |
| [infra.md](infra.md) | A stack, o que roda no contêiner, onde ficam os dados e como é o deploy |
| [escopo-produto.md](escopo-produto.md) | A ideia do BUSÃO: chatbot no WhatsApp e app web com mapa |
| [produto-x-api.md](produto-x-api.md) | Se o plano da API atende ao produto, o que falta e como entra o tempo real |
| [plano-fases.md](plano-fases.md) | O plano de construção por fases, as APIs testadas e o que fica para depois |

## Decisões tomadas

| Decisão | Motivo |
| --- | --- |
| Trilha Prefeitura do Rio | Problema de dados com nota objetiva; três do time são de dados |
| Um serviço Python só, em Docker | Scripts da organização são Python; modelo e API no mesmo processo; uma stack e um deploy |
| Parquet com DuckDB para os dados do modelo | Só leitura, consulta SQL sobre arquivo, pouca memória |
| SQLite para o estado, por enquanto | Triagens e decisões precisam sobreviver a um reinício; um arquivo num volume resolve hoje. Postgres fica para quando houver assinaturas de usuário |
| Sem PHP ou Node hoje | Uma segunda stack não rende ponto e dobra o deploy |
| Uma função `prever` para a API e para o CSV | A API e a entrega nunca divergem |
| Detector por regras, triagem com modelo de linguagem | Atende ao pedido de "modelo diferente" da Prefeitura |
| Produto fica para depois do modelo | Primeiro o modelo roda nos dados e a API bate com os CSVs |

## Ordem de trabalho

1. Tratar os dados e gerar as tabelas.
2. Modelo de previsão medido nos exemplos com o script da organização.
3. Gerar os dois CSVs obrigatórios e enviar a primeira entrega.
4. Subir a API em cima da mesma função de previsão.
5. Conferir a API contra os CSVs entregues.
6. Detector de eventos e agente de triagem.
7. Produto: telas do passageiro e do operador.

## Em aberto

- A nota real nos casos de entrega: o gabarito fica com os jurados. Fora da amostra, a previsão faz 77,4%.
- Onde fazer o deploy.
- Onde entra o operador humano, já que o produto é voltado ao passageiro e o Nível 3 pede revisão humana.
- Caminho de teste para os jurados pela web, sem depender do WhatsApp.
- Busca de trajeto de um ponto até um destino: boa ideia, fora do escopo de hoje.
