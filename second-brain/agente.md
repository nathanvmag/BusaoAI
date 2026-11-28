# Os agentes

O fluxo agêntico do BUSÃO tem **dois agentes**: o agente investigador e o agente do passageiro. Os dois usam as mesmas ferramentas. Um operador humano decide o que chega ao público.

A previsão de chegada (Nível 1) e o detector de eventos (Nível 2) são código, sem modelo de linguagem. Ver [api-e-dados.md](api-e-dados.md). O que entra hoje e em que ordem está em [plano-fases.md](plano-fases.md).

## Por que o desenho é assim

### O que a rubrica premia

Fluxo Agêntico vale 20 pontos. A nota 5 pede três coisas: o fluxo funciona de ponta a ponta, cada decisão é rastreável e o agente sabe quando chamar o humano.

| Conta como fluxo agêntico | Não conta |
| --- | --- |
| A IA recebe uma tarefa real, escolhe os passos, usa ferramentas e entrega um resultado conferido | Chat em cima de um prompt |
| Pedido de confirmação humana registrado | Sequência fixa de prompts |
| Agentes revisando o trabalho uns dos outros | IA que só gera texto para a tela |

Na demonstração, o jurado faz o papel do usuário, dá uma tarefa ao agente e confere o resultado. O jurado pode usar o celular.

### O código calcula, o agente decide

O caso principal tem 1,8 milhão de registros de GPS. Esses registros nunca entram no modelo de linguagem: se entrassem, o modelo erraria e inventaria números. A rubrica de Engenharia dá nota 1 exatamente para isso ("alucina; quebra com dado real").

A divisão fica assim:

- **Código:** limpeza, projeção no traçado, previsão e detector. É determinístico, testável e auditável.
- **Agentes:** fazem perguntas pequenas ao código, por meio das ferramentas, e decidem o que fazer com as respostas.

O detector ser por regras tem um bônus. A trilha exige que quem avalia o alerta seja um modelo diferente de quem o gerou: "o mesmo modelo com outro prompt não atende ao pedido". Regra gerando e modelo de linguagem avaliando cumpre isso. Os dois nomes ficam gravados em cada linha.

## Visão geral

```
 CIDADÃO (WhatsApp / web)                         OPERADOR (tela)
        │                                                ▲
        ▼                                                │ aceita / rejeita / ajusta
 ┌──────────────────┐   denúncia     ┌──────────────────┴─┐
 │ AGENTE DO         │ ─────────────▶ │ AGENTE             │◀── evento ── DETECTOR
 │ PASSAGEIRO        │                │ INVESTIGADOR       │            (regras, código)
 │ responde, assina, │ ◀───────────── │ investiga, tenta   │
 │ avisa             │  aviso aprovado│ derrubar a própria │
 └──────────────────┘                └────────────────────┘     hipótese, recomenda
        │                                     │
        └──────── ferramentas compartilhadas ─┘
   previsão · passagens no ponto · veículos · trajeto · trânsito (TomTom)
   incidentes (TomTom) · chuva · feriado · decisões anteriores
```

## Agente investigador

É a peça central do fluxo. Ele recebe um caso, investiga com as ferramentas, decide se vale avisar alguém e entrega a recomendação para o operador confirmar.

### Os dois tipos de caso

| Origem | Exemplo | O que ele apura |
| --- | --- | --- |
| Evento do detector | "Buraco de 31 min na linha 371, ponto Albano" | Se o evento é real e se muda a espera de alguém |
| Denúncia de cidadão | "O 371 passou direto no ponto Albano às 14h05" | Se o GPS mostra algum veículo passando pelo ponto sem parar |

É um agente só de propósito. Investigar um buraco de intervalo e investigar uma denúncia são a mesma tarefa: conferir uma hipótese com o GPS e com o contexto. Dois agentes fariam o mesmo trabalho com prompts diferentes.

### O que entra

Um evento, no formato de `referencias/modelo-eventos.csv`. A denúncia vira um evento com `tipo = denuncia_passou_direto` e `modelo_detector = cidadao`.

| Campo | Exemplo |
| --- | --- |
| `id_evento` | `ev-0001` |
| `detectado_em` | `2026-01-03T14:08:40Z` |
| `tipo` | `buraco`, `comboio`, `desvio`, `atraso`, `nao_saiu`, `denuncia_passou_direto` |
| `servico`, `id_veiculo`, `stop_id` | `371`, vazio, `4124O00003C0` |
| `descricao` | "Intervalo de 31 min no ponto Albano, sentido Praça Seca." |
| `evidencia` | Os registros de GPS que sustentam o evento |
| `confianca` | `0.72` |
| `modelo_detector` | `regra-intervalo-v1` ou `cidadao` |

### O que sai

Uma triagem, com as colunas de `referencias/modelo-decisoes.csv`.

| Campo | Quem preenche | Exemplo |
| --- | --- | --- |
| `avaliado_em`, `modelo_triagem` | Agente | `claude-sonnet-5-5` |
| `confianca_triagem` | Agente | `0.80` |
| `recomendacao` | Agente | `avisar` ou `nao_avisar`; numa denúncia, `registrar` ou `inconclusiva` |
| `texto_sugerido` | Agente | "Linha 371 sentido Praça Seca com intervalo acima do normal. Próximo ônibus em 6 min no ponto Albano." |
| `justificativa` | Agente | "Intervalo é mais de 3 vezes a mediana e há veículo a caminho." |
| `decisao_humana` | Operador | `aceitou`, `rejeitou` ou `ajustou` |
| `operador`, `decidido_em`, `texto_final` | Operador | Nome, hora e o texto que vale |

### O que faz dele um agente, e não um script

1. **Escolhe os passos.** O caminho depende do tipo de caso e do que ele vai descobrindo:
   - num comboio, olha se ficou um buraco atrás do grupo;
   - num atraso, olha o trânsito e os incidentes no trecho;
   - numa denúncia, olha as passagens no ponto e o trajeto do veículo.
2. **Tenta derrubar a própria conclusão.** Antes de recomendar, faz pelo menos uma consulta que poderia mostrar que ele está errado:
   - concluiu que há buraco de intervalo: confere se já existe ônibus a 2 minutos do ponto, o que tornaria o aviso inútil;
   - vai culpar um incidente: confere a data de início dele, porque a TomTom lista vias fechadas há meses.
3. **Mede o impacto em quem está no ponto.** A pergunta que decide é: **isso muda a espera de alguém?** Um comboio sem buraco atrás não muda. Um buraco de 30 minutos numa linha de 10 em 10 muda. É a ideia central do projeto: avisar só quando importa.
4. **Decide e dá o grau de confiança.** A confiança cai quando falta dado: veículo sem traçado, poucas passagens no ponto, GPS espaçado.
5. **Redige o aviso.** O texto é curto e diz a linha, o sentido, o ponto e os minutos. Todo número do texto sai de uma ferramenta; o agente não estima de cabeça.
6. **Chama o humano.** Nenhum aviso vai ao público sem o operador. Além disso, ele marca o caso como **precisa de atenção** em três situações: confiança baixa, ferramentas que se contradizem ou evento que afeta muitos pontos. O operador vê esses casos primeiro.
7. **Deixa rastro.** Cada triagem grava o caso, cada ferramenta chamada (com entrada e saída resumida), o modelo usado, a recomendação e a decisão humana.

### Roteiro por tipo de caso

| Tipo | O que o agente confere | Costuma virar aviso quando |
| --- | --- | --- |
| Buraco de intervalo | Mediana do ponto na última hora; ônibus a caminho; previsão do próximo | O intervalo passa do dobro da mediana e o próximo ainda demora |
| Comboio | Se há buraco atrás do grupo | Só se o comboio deixou um buraco |
| Desvio | Trajeto do veículo; se outro veículo da linha fez o mesmo; pontos pulados | Dois ou mais veículos desviam no mesmo trecho |
| Atraso | Ritmo do veículo contra o tempo típico dos trechos; trânsito e incidentes no trecho | O atraso se mantém por vários trechos |
| Viagem que não saiu | Passagens no ponto inicial; veículos parados no terminal | Com cautela: falta de registro não prova que não houve viagem |
| Denúncia de "passou direto" | Passagens no ponto na janela informada; trajeto e velocidade do veículo perto do ponto | O GPS mostra veículo da linha passando pelo ponto sem desacelerar. Vira registro para o operador, nunca aviso ao público |

## Agente do passageiro

Conversa com o cidadão pelo WhatsApp e pela web, e age em nome dele.

| Pedido | Ferramentas |
| --- | --- |
| "Quando chega o 371 no meu ponto?" | `consultar_previsao`, `consultar_veiculos` |
| "Como está a linha 371?" | `consultar_veiculos`, `consultar_eventos` |
| "Vou pegar muito trânsito?" | `consultar_transito` |
| "Que horas eu saio de casa?" | `consultar_previsao`, localização compartilhada, posição do ponto |
| "Acompanha o 371 pra mim" / "Para de acompanhar" | `gerenciar_assinaturas` |
| "O ônibus passou direto" | `registrar_denuncia`, que abre um caso para o agente investigador |

Regras:

- **Informa e encaminha, mas não decide nada que afete outras pessoas.** Avisos para assinantes e denúncias passam pelo investigador e pelo operador.
- **Todo número sai de uma ferramenta.** Na resposta vão também a idade do último GPS ("há 2 minutos") e a margem de erro da previsão.
- **Responde na língua de quem escreve.**
- **Não usa endereço digitado como fonte principal.** A busca de endereço da TomTom errou "Olegário Maciel 122" no teste. No WhatsApp, a fonte é a localização que a pessoa compartilha.

## Ferramentas

Cada ferramenta é uma função do próprio serviço, a mesma que atende a rota da API. Todas recebem `em`, o instante simulado, e só enxergam dados anteriores a ele.

| Ferramenta | Entrada | Devolve | Quem usa |
| --- | --- | --- | --- |
| `consultar_passagens` | `stop_id`, `servico`, `em`, `janela_min` | Últimas passagens no ponto, intervalos e mediana | Investigador |
| `consultar_veiculos` | `servico`, `sentido`, `em` | Ônibus ativos, posição no traçado e idade do último GPS | Os dois |
| `consultar_previsao` | `stop_id`, `servico`, `em` | Próximas chegadas previstas e a origem da conta | Os dois |
| `consultar_trajeto` | `id_veiculo`, `em`, `janela_min` | Posições recentes, velocidade e distância ao traçado | Investigador |
| `consultar_roteiro` | `shape_id` | Pontos em ordem, com distância | Os dois |
| `consultar_transito` | Pontos do trecho | Velocidade atual contra velocidade livre (TomTom Flow) | Os dois |
| `consultar_incidentes` | `lat`, `lon`, `raio_m` | Incidentes próximos com tipo, atraso e início (TomTom, consultado em cache a cada 5 min) | Investigador |
| `consultar_chuva` | `lat`, `lon` | Chuva atual e na próxima hora (Open-Meteo) | Investigador |
| `consultar_feriado` | Data | Se é feriado, ou se há feriado logo antes ou depois (BrasilAPI e lista do Rio) | Investigador |
| `consultar_decisoes` | `tipo`, `servico` | Decisões recentes do operador em casos parecidos | Investigador |
| `consultar_eventos` | `servico`, `em` | Eventos abertos da linha e o que o operador decidiu | Passageiro |
| `gerenciar_assinaturas` | Telefone, linhas, ponto | Nova lista de linhas acompanhadas | Passageiro |
| `registrar_denuncia` | Telefone, linha, ponto, horário | Número do caso aberto para o investigador | Passageiro |

Regra para todas: **respostas pequenas.** No máximo umas dez linhas por chamada. O agente pede mais se precisar.

Chuva, feriado e incidentes são de hoje. Só se cruzam com o GPS ao vivo, nunca com os acervos, que têm as datas trocadas.

## Onde o humano entra: pelo risco

O operador entra onde um erro do agente atinge muita gente ou acusa alguém.

| Ação | Quem decide | Por quê |
| --- | --- | --- |
| Responder "quando chega o 371?" | O agente do passageiro, direto | É só informação, e a resposta já traz a margem de erro e a idade do GPS |
| Mandar aviso para os assinantes de uma linha | **O operador** | Um alarme falso atinge milhares de pessoas e destrói a confiança no serviço |
| Registrar "ônibus passou direto" | **O operador** | Envolve a conduta de um motorista. O GPS manda um registro a cada 10 a 27 s e pode esconder uma parada curta. O texto nunca afirma que o motorista errou |
| Casos de confiança baixa, ferramentas que se contradizem ou eventos que afetam muitos pontos | O investigador marca "precisa de atenção" | É o "sabe quando chamar o humano" da nota 5 |

Na tela, o operador vê o rastro do caso: as ferramentas chamadas, o que cada uma devolveu e a justificativa. Ele não vê só a recomendação.

Há também um ciclo de aprendizado. A ferramenta `consultar_decisoes` mostra ao investigador como o operador decidiu em casos parecidos, e ele mantém o mesmo critério. É o caminho mais barato para chegar perto da meta de 85% de concordância.

## A demo: um ciclo que o jurado fecha sozinho

1. O jurado entra no WhatsApp e pergunta quando chega um ônibus num ponto. A resposta vem com dados ao vivo e com o "há X minutos" do GPS.
2. Ele pede para acompanhar a linha.
3. O detector acha um buraco de intervalo ao vivo. O investigador apura e recomenda um aviso.
4. Alguém aprova na tela do operador. Pode ser o próprio jurado, com o `OPERADOR_TOKEN`.
5. O aviso chega no celular do jurado, com uma linha alternativa no mesmo ponto.

Esse roteiro mostra os três níveis do desafio numa demonstração só: previsão, evento e triagem com humano.

**Reserva:** se não houver evento ao vivo na hora, o jurado denuncia um "passou direto" e acompanha a investigação até a tela do operador. Outra opção é o replay, com o relógio simulado visível.

## O que ficou de fora de propósito

As notas do time falam em "agentes ativando outros agentes", com um agente para categorizar, outro para relacionar eventos, outro para trajeto. Este desenho não segue isso.

- **Tempo:** cada agente a mais é mais um prompt para ajustar, mais um ponto de falha e mais latência.
- **Nota:** a rubrica não premia quantidade de agentes. Premia decisão, verificação e humano no fluxo.
- **Onde essas ideias foram parar:** categorizar e relacionar eventos viraram etapas do investigador.

## Limites e proteções

- **Evento é candidato, não fato.** Os dados não trazem cancelamento nem desvio confirmado pela SMTR. O texto do aviso não afirma o que os dados não mostram.
- **Sem número inventado.** Minutos, pontos e linhas do texto vêm das ferramentas.
- **Laço limitado.** No máximo 8 chamadas de ferramenta por caso. Se estourar, o investigador encerra com confiança baixa e marca "precisa de atenção".
- **Falha de ferramenta não vira decisão.** Se uma consulta falha, o agente registra a falha e não recomenda aviso com base no que não viu.
- **Detector e triagem são modelos diferentes.** O detector é regra; a triagem é modelo de linguagem.
- **Teto de gasto.** `TRIAGENS_POR_HORA` limita as chamadas ao investigador. Ver [infra.md](infra.md).

## Como medir

**Concordância entre a IA e o operador**, a meta do Nível 3 (85%):

- `aceitou` e `ajustou` contam como concordância com a recomendação.
- `rejeitou` conta como discordância.
- Concordância = decisões concordantes ÷ decisões totais.

**Cuidado com o número inflado.** Se o operador vê a recomendação antes de decidir, ele tende a concordar. Para um número honesto, separem uns 20 casos em que o operador decide **sem ver** a recomendação. No README e no pitch, mostrem os dois números lado a lado.

## Escolha técnica

- **Onde roda:** no próprio serviço Python do time, com a API de mensagens do Claude e uso de ferramentas. O laço fica no repositório, onde os jurados leem.
- **Modelo:** `claude-sonnet-5-5` nos dois agentes. Dá para trocar por variável de ambiente: `MODELO_TRIAGEM` e `AGENTE_MODELO`. O controle de profundidade é o `effort`:
  - agente do passageiro em `low`, para responder rápido no WhatsApp;
  - investigador em `medium`.
- **Saída do investigador:** estruturada e validada por esquema, com os campos da tabela "O que sai". Assim o `decisoes.csv` nunca recebe uma linha quebrada.
- **Recusas do modelo:** se o modelo recusar um pedido por política, a API refaz a chamada num modelo substituto (`fallbacks: "default"`).
- **Custo medido:** cerca de US$ 0,02 por triagem (7 a 13 mil tokens de entrada e 500 a 800 de saída), em 10 triagens reais. O orçamento do time é de US$ 100.
- **WhatsApp:** pela Cloud API da Meta. O webhook precisa responder rápido, então a resposta do agente vai numa mensagem separada.
- **Chaves:** `ANTHROPIC_API_KEY` e `TOMTOM_API_KEY` ficam em variável de ambiente no deploy, nunca no repositório, que é público.
- **Ao implementar,** seguir a documentação do SDK em vez de escrever as chamadas de memória.

## Como isso pontua

| Rubrica de Fluxo Agêntico | Onde está neste desenho |
| --- | --- |
| Nota 3: um agente funcional com ferramentas | Os dois agentes e as ferramentas compartilhadas |
| Nota 4: várias etapas, confere o próprio resultado, revisão humana encaixada | Passos 1, 2 e 6 do investigador e a tela do operador |
| Nota 5: ponta a ponta, cada decisão rastreável, sabe quando chamar o humano | O ciclo da demo, o rastro de cada caso e a marcação "precisa de atenção" |

## O que fica para depois

- Trajeto de A até B com baldeação. Ver "Planos futuros" em [plano-fases.md](plano-fases.md).
- Publicar os avisos aprovados como feed GTFS-realtime, o bônus do desafio.
- Abrir as ferramentas num servidor MCP, se sobrar tempo na Fase 3.

## Estado

Implementado e testado: 69 testes com modelo simulado cobrem as ferramentas, o laço, o registro e as rotas. O investigador também rodou com o modelo de verdade nos 10 eventos da linha 371 do caso adicional: 7 recomendações de avisar e 3 de não avisar, com 4 ou 5 consultas cada. O `decisoes.csv` sai de `GET /v1/decisoes.csv` depois que uma pessoa decidir os alertas, o que ainda não aconteceu.

Onde está cada parte:

| Arquivo | Papel |
| --- | --- |
| `agente/ferramentas.py` | As sete consultas, presas à linha e ao instante do evento |
| `agente/triagem.py` | O laço do agente, o texto de instrução e a validação da resposta |
| `agente/registro.py` | Triagens e decisões em SQLite, a fila do operador e a concordância |
| `api/app.py` | Rotas `/v1/triagens`, `/v1/triagens/{id}/decisao`, `/v1/decisoes/resumo` e `/v1/decisoes.csv` |

Diferenças em relação ao desenho acima:

- São sete ferramentas: entrou `consultar_intervalos`, que resume a linha por sentido.
- O estado fica em SQLite, não em Postgres: um arquivo, sem servidor para subir. No deploy ele mora num volume.
- Se o modelo recusar um pedido por política, a API refaz a chamada num modelo substituto. Desliga com `TRIAGEM_FALLBACK=0`.
- O agente do passageiro já existe, no WhatsApp e em `POST /v1/agente/conversa`, com seis ferramentas próprias. Ver [estado-atual.md](estado-atual.md).
- Do desenho, ainda faltam:
  - as ferramentas `consultar_transito`, `consultar_incidentes`, `consultar_chuva` e `consultar_feriado`;
  - as assinaturas (`gerenciar_assinaturas`);
  - a denúncia de "passou direto" (`registrar_denuncia`) e o tipo de caso `denuncia_passou_direto` no investigador.
