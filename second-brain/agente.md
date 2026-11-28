# O agente de triagem

A parte agêntica do projeto é **uma só**: o agente de triagem do Nível 3. Ele recebe um alerta do detector, investiga com ferramentas, decide se vale avisar o passageiro e entrega a decisão para um operador humano confirmar.

Previsão de chegada (Nível 1) e detector de eventos (Nível 2) são código, sem modelo de linguagem. Ver [api-e-dados.md](api-e-dados.md).

## Onde ele fica no fluxo

```
 GPS + GTFS ──▶ previsão (código) ──▶ detector por regras (código) ──▶ EVENTO candidato
                                                                            │
                                                                            ▼
                                                        ┌──────── AGENTE DE TRIAGEM ────────┐
                                                        │ 1. lê o evento                    │
                                                        │ 2. escolhe e chama ferramentas    │
                                                        │ 3. confere a própria conclusão    │
                                                        │ 4. recomenda e redige o aviso     │
                                                        └──────────────┬────────────────────┘
                                                                       ▼
                                                     OPERADOR aceita, rejeita ou ajusta
                                                                       ▼
                                                     decisão gravada  ──▶  aviso ao passageiro
```

## O que entra e o que sai

**Entra:** um evento, no formato de `referencias/modelo-eventos.csv`.

| Campo | Exemplo |
| --- | --- |
| `id_evento` | `ev-0001` |
| `detectado_em` | `2026-01-03T14:08:40Z` |
| `tipo` | `buraco`, `comboio`, `desvio`, `atraso`, `nao_saiu` |
| `servico`, `id_veiculo`, `stop_id` | `371`, vazio, `4124O00003C0` |
| `descricao` | "Intervalo de 31 min no ponto Albano, sentido Praça Seca." |
| `evidencia` | Os registros de GPS que sustentam o evento |
| `confianca` | `0.72` |
| `modelo_detector` | `regra-intervalo-v1` |

**Sai:** uma triagem, com as colunas de `referencias/modelo-decisoes.csv`.

| Campo | Quem preenche | Exemplo |
| --- | --- | --- |
| `avaliado_em`, `modelo_triagem` | Agente | `claude-sonnet-5-5` |
| `confianca_triagem` | Agente | `0.80` |
| `recomendacao` | Agente | `avisar` ou `nao_avisar` |
| `texto_sugerido` | Agente | "Linha 371 sentido Praça Seca com intervalo acima do normal. Próximo ônibus em 6 min no ponto Albano." |
| `justificativa` | Agente | "Intervalo é mais de 3 vezes a mediana e há veículo a caminho." |
| `decisao_humana` | Operador | `aceitou`, `rejeitou` ou `ajustou` |
| `operador`, `decidido_em`, `texto_final` | Operador | Nome, hora e o texto que vale |

## As sete funcionalidades

### 1. Investigar o alerta

O agente não aceita o evento como fato. Ele escolhe quais consultas fazer conforme o tipo e o que já descobriu. Não é uma sequência fixa: num comboio ele olha o que vem atrás; num desvio ele olha o trajeto do veículo.

### 2. Conferir a própria conclusão

Antes de recomendar, faz pelo menos uma consulta que poderia derrubar a hipótese. Exemplo: concluiu que há buraco de intervalo, então confere se existe ônibus a menos de 2 minutos do ponto, o que tornaria o aviso inútil.

### 3. Medir o impacto no passageiro

A pergunta que decide é: **isso muda a espera de quem está no ponto?** Um comboio sem buraco atrás não muda. Um buraco de 30 minutos numa linha de 10 em 10 muda. Essa é a ideia central do projeto: avisar só quando importa.

### 4. Decidir e dar o grau de confiança

Devolve `avisar` ou `nao_avisar` com uma confiança de 0 a 1. A confiança cai quando falta dado: veículo sem traçado, poucas passagens no ponto, GPS espaçado.

### 5. Redigir o aviso

Texto curto, para o passageiro: linha, sentido, ponto e minutos. Todo número do texto precisa ter saído de uma ferramenta. O agente não estima de cabeça.

### 6. Chamar o humano

Nenhum aviso vai ao público sem o operador. Além disso, o agente marca o caso como **precisa de atenção** quando a confiança é baixa, quando as ferramentas se contradizem ou quando o evento afeta muitos pontos. O operador vê esses primeiro.

### 7. Deixar rastro

Cada triagem grava: o evento, cada ferramenta chamada com entrada e saída resumida, o modelo usado, a recomendação e a decisão humana. É isso que torna "cada decisão rastreável", exigência da nota 5.

## Ferramentas

Cada ferramenta é uma função do próprio serviço, a mesma que atende a rota da API. Todas recebem `em`, o instante simulado, e só enxergam dados anteriores a ele.

| Ferramenta | Entrada | Devolve | Para decidir |
| --- | --- | --- | --- |
| `consultar_passagens` | `stop_id`, `servico`, `em`, `janela_min` | Últimas passagens no ponto, intervalos e mediana | O intervalo é anormal aqui? |
| `consultar_veiculos` | `servico`, `sentido`, `em` | Ônibus ativos, posição no traçado e idade do último GPS | Tem ônibus a caminho? |
| `consultar_previsao` | `stop_id`, `servico`, `em` | Próximas chegadas previstas e a origem da conta | Quanto falta para o próximo? |
| `consultar_trajeto` | `id_veiculo`, `em`, `janela_min` | Posições recentes e distância ao traçado | Saiu do trajeto ou é ruído de GPS? |
| `consultar_roteiro` | `shape_id` | Pontos em ordem, com distância | Quais pontos o evento afeta? |
| `consultar_decisoes` | `tipo`, `servico` | Decisões recentes do operador em casos parecidos | Como o operador tratou casos assim? |

A última é a que aproxima o agente da meta de 85% de concordância: ele vê como o operador decidiu antes e mantém o mesmo critério.

Regra para todas: **respostas pequenas.** No máximo umas dez linhas por chamada. O agente pede mais se precisar.

## Roteiro por tipo de evento

| Tipo | O que o agente confere | Costuma virar aviso quando |
| --- | --- | --- |
| Buraco de intervalo | Mediana do ponto na última hora; ônibus a caminho; previsão do próximo | O intervalo passa do dobro da mediana e o próximo ainda demora |
| Comboio | Se há buraco atrás do grupo | Só se o comboio deixou um buraco |
| Desvio | Trajeto do veículo; se outro veículo da linha fez o mesmo; pontos pulados | Dois ou mais veículos desviam no mesmo trecho |
| Atraso | Ritmo do veículo contra o tempo típico dos trechos | O atraso se mantém por vários trechos |
| Viagem que não saiu | Passagens no ponto inicial; veículos parados no terminal | Com cautela: falta de registro não prova que não houve viagem |

## Limites e proteções

- **Evento é candidato, não fato.** Os dados não trazem cancelamento nem desvio confirmado pela SMTR. O texto do aviso não afirma o que os dados não mostram.
- **Sem número inventado.** Minutos, pontos e linhas do texto vêm das ferramentas.
- **Laço limitado.** No máximo 8 chamadas de ferramenta por triagem. Se estourar, encerra com confiança baixa e marca "precisa de atenção".
- **Falha de ferramenta não vira decisão.** Se uma consulta falha, o agente registra a falha e não recomenda aviso com base no que não viu.
- **Detector e triagem são modelos diferentes.** O detector é regra; a triagem é modelo de linguagem. Os dois nomes ficam gravados em cada linha, como a Prefeitura pede.

## Como medir

**Concordância entre IA e operador**, a meta do Nível 3 (85%):

- `aceitou` e `ajustou` contam como concordância com a recomendação (avisar ou não).
- `rejeitou` conta como discordância.
- Concordância = decisões concordantes ÷ decisões totais.

Esse número aparece no README e no pitch, ao lado da nota de previsão.

## Escolha técnica

- **Onde roda:** no próprio serviço Python do time, usando a API de mensagens do Claude com uso de ferramentas. O laço fica no repositório, onde os jurados leem.
- **Modelo:** `claude-sonnet-5-5`.
- **Saída final:** estruturada e validada por esquema, com os campos da tabela "Sai" acima.
- **Custo estimado:** cerca de US$ 0,09 por triagem (aproximadamente 30 mil tokens de entrada e 2,5 mil de saída). É estimativa, ainda não medida. O orçamento do time é de US$ 100.
- **Chave da API:** em variável de ambiente no deploy, nunca no repositório, que é público.
- Ao implementar, seguir a documentação do SDK em vez de escrever as chamadas de memória.

## Como isso pontua

| Rubrica de Fluxo Agêntico | Onde está neste desenho |
| --- | --- |
| Nota 3: um agente funcional com ferramentas | Funcionalidade 1 e as seis ferramentas |
| Nota 4: várias etapas, confere o próprio resultado, revisão humana encaixada | Funcionalidades 2 e 6 |
| Nota 5: ponta a ponta, cada decisão rastreável, sabe quando chamar o humano | Funcionalidades 6 e 7 |

## O que fica para depois

- Agente que responde perguntas do passageiro em linguagem natural.
- Busca de trajeto de um ponto até um destino.
- Publicação dos avisos como feed GTFS-realtime (é o bônus do desafio).

## Estado

Implementado e testado com um modelo simulado: 63 testes cobrem as ferramentas, o laço, o registro e as rotas. Ainda não rodou com o modelo de verdade, porque depende da chave da API no serviço. O `decisoes.csv` sai de `GET /v1/decisoes.csv` depois que uma pessoa decidir os alertas.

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
