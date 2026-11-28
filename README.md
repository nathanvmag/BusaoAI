# Busão AÍ · Monitor Inteligente da Mobilidade

Builders Day Rio, 28/11/2026.

- **Nome do time e do app:** Busão AÍ
- **Integrantes:** Daniel, Nathan, Nathasha e Vic
- **Trilha:** Prefeitura do Rio

> Projeto em construção. Este README será completado até a entrega.

## Problema

Cerca de 3 milhões de passageiros usam por dia o transporte municipal do Rio. No ponto de ônibus não há informação de quando o próximo veículo chega. A SMTR publica o planejado (GTFS) e recebe a posição de cada veículo por GPS, mas as duas coisas não são cruzadas em tempo real.

## O que já funciona

**Previsão de chegada (Nível 1).** Para um veículo e um ponto, o serviço diz quando ele chega.

| Medida | Resultado |
| --- | --- |
| Dentro de 2 minutos, rede inteira, dia fora do treino | **77,4%** em 64.184 pedidos de 308 linhas |
| Dentro de 2 minutos, cinco exemplos da organização | **78,2%** |
| Linha de base da organização no caso principal | 41,4% |
| Regra de bolso da organização (1,3 min por ponto) | 46,0% |

A nota real dos casos de entrega fica com os jurados. Os números acima são de um sábado do histórico que não entrou no treino. Detalhes e limites em [second-brain/validacao.md](second-brain/validacao.md).

Entregas de previsão (a organização passou a tratar os CSVs como opcionais; a previsão no deploy é o que é exigido):

- [entregas/previsoes-caso-principal.csv](entregas/previsoes-caso-principal.csv): 42.480 pedidos
- [entregas/previsoes-caso-adicional.csv](entregas/previsoes-caso-adicional.csv): 226 pedidos

**Detector de eventos (Nível 2).** Regras sobre as passagens dos veículos pelos pontos: comboio, buraco de intervalo, desvio e atraso. Cada evento é um candidato, com evidência e grau de confiança.

- [entregas/eventos.csv](entregas/eventos.csv): 861 eventos dos dois sábados

As passagens calculadas reproduzem 99,2% das chegadas observadas da organização, e os intervalos batem com os guias dos exemplos. "Viagem que não saiu" não é detectada.

**Agente de triagem (Nível 3).** Para cada evento, um agente investiga com sete ferramentas (intervalos, passagens, frota, previsão, trajeto, roteiro e decisões anteriores do operador), confere a própria conclusão e recomenda avisar ou não o passageiro. Um operador humano aceita, rejeita ou ajusta, e só então a decisão é gravada. Cada consulta do agente fica no rastro da triagem.

O detector é feito de regras e a triagem usa um modelo de linguagem (`claude-sonnet-5-5`): são avaliadores diferentes, como a Prefeitura pede.

O agente já rodou com o modelo de verdade nos 10 eventos da linha 371 do caso adicional: 7 recomendações de avisar e 3 de não avisar, com 4 ou 5 consultas cada.

**Painel do operador**, em `/operador`: retrato da frota no horário simulado, intervalos e eventos por linha, a fila de triagem com o rastro das consultas do agente, e os botões de aceitar, ajustar e rejeitar. A concordância entre o agente e o operador e o gasto do agente aparecem no topo.

**Agente do passageiro**, pelo WhatsApp (Cloud API da Meta, em `/webhooks/whatsapp`) e pela rota `POST /v1/agente/conversa`. Ele usa seis ferramentas sobre a mesma API: buscar pontos por nome ou localização, próximos ônibus num ponto, ônibus de uma linha, linhas que ligam uma origem a um destino, previsão para quem já está no ônibus e busca de linhas.

**Dados ao vivo**, com uma chave no painel do operador. O padrão é o replay, que funciona como sempre: o GPS de sábados do histórico e o horário simulado. Ligada a chave, o serviço inteiro (painel, WhatsApp, MCP e API) passa a usar o GPS de agora, do GTFS-Realtime da Prefeitura (`dados.mobilidade.rio/gtfs/realtime/onibus/vehicle-positions`), e o relógio de verdade.

- O coletor consulta o feed a cada 30 s, mesmo no replay, para a chave já ter histórico quando for ligada. O feed não traz a linha nem o traçado: os dois saem do `route_id`, do `direction_id` e do `trip_id`, que batem com o GTFS do roteiro. Cerca de 99% dos ônibus ficam localizados.
- A troca exige o `X-Operador-Token` e fica registrada (quem e quando) no SQLite, então sobrevive a um reinício. `GET /v1/fonte` mostra a chave e a saúde do feed.
- Se o feed cair com a chave ligada, o serviço continua no ao vivo, sem ônibus, e o painel mostra o aviso. Não volta sozinho ao replay.
- Pedidos com `em` de mais de 2 horas atrás continuam respondidos pelo replay. A API do desafio responde igual com a chave em qualquer posição.
- Triagens feitas ao vivo ficam marcadas, e o `decisoes.csv` continua só com as do replay.

**Servidor MCP**, em `/mcp`: as mesmas seis ferramentas do agente do passageiro, para quem quiser usar a própria IA (Claude, ChatGPT, Cursor ou qualquer cliente MCP) em vez do nosso WhatsApp. São só consultas, sem gravar nada, e não passam pelo nosso modelo. Como conectar:

- **Remoto** (Streamable HTTP): adicione o conector com a URL `https://busaoai.digitalnvm.com/mcp`. No Claude Code: `claude mcp add --transport http busao-ai https://busaoai.digitalnvm.com/mcp`.
- **Local** (stdio), com o repositório e as dependências instaladas: `python -m api.servidor_mcp`. Num arquivo de configuração de cliente MCP:

```json
{"mcpServers": {"busao-ai": {"command": "python", "args": ["-m", "api.servidor_mcp"], "cwd": "/caminho/do/repositorio",
                              "env": {"RELOGIO_INICIAL": "2026-01-03T14:10:00Z"}}}}
```

Depois é só perguntar à IA, por exemplo: "quando passa o 371 no Maracanã?".

## O que ainda falta

- Uma pessoa do time decidir os alertas triados, para gerar o `decisoes.csv`.
- Tela para o passageiro.
- Deploy público.

## Como a previsão é feita

1. Os pontos pedidos são localizados num traçado da linha, na ordem do trajeto.
2. O último GPS do veículo é projetado nesse traçado, para saber quanto do trecho atual falta.
3. A chegada soma o tempo típico de cada trecho à frente: a mediana do que os ônibus levaram naquele trecho em três sábados do histórico.
4. Trecho sem histórico usa o tempo planejado do GTFS, corrigido. Sem nada, vale 1,3 minuto por ponto. Nenhum pedido fica em branco.

Só entra na conta o GPS medido antes do instante da previsão e recebido em um minuto anterior a ele, como manda o desafio.

## Arquitetura

Um serviço Python só, em Docker.

| Pasta | Papel |
| --- | --- |
| `preparo/` | Transforma os dados brutos nas tabelas: roteiro, tempos por trecho e GPS do replay |
| `nucleo/` | A previsão e tudo de que ela depende. Uma função só atende o CSV e a API |
| `api/` | Rotas HTTP (FastAPI), WhatsApp e servidor MCP |
| `scripts/` | Geração das entregas e validação |
| `data/modelo/`, `data/replay/` | Tabelas Parquet que o serviço lê |
| `agente/` | Agente de triagem: ferramentas, laço e registro das decisões |
| `tests/` | 445 testes automáticos |
| `second-brain/` | Planejamento e decisões |

A API e os CSVs usam a mesma função de previsão. Um teste passa todos os 42.706 pedidos oficiais pela API e compara com os arquivos entregues, linha a linha.

Onde entram os agentes e a decisão humana: o agente de triagem avalia cada evento do detector e deixa uma recomendação na fila; nenhum aviso é gravado como publicado sem a decisão de um operador. O detalhe está em [second-brain/agente.md](second-brain/agente.md).

Como a IA foi usada para construir: o código, os testes e a documentação foram escritos no dia do evento com o Claude Code, com o time decidindo o escopo e revisando.

## Rodar

```bash
docker compose up --build
```

Abra <http://localhost:8000/operador> para o painel do operador, ou <http://localhost:8000/docs> para testar as rotas.

Exemplo para testar a previsão: em `POST /v1/previsoes`, envie

```json
{
  "feita_em": "2026-01-03T14:10:00Z",
  "id_veiculo": "SA-00001",
  "stop_ids": ["3065O00003C0", "3065O00004C0", "3065O00005C0"]
}
```

A resposta traz a chegada prevista em cada ponto. São as mesmas três primeiras linhas de `entregas/previsoes-caso-adicional.csv`.

Outras rotas:

| Rota | Para quê |
| --- | --- |
| `GET /v1/pontos/{stop_id}/previsoes?em=` | Próximos ônibus a chegar num ponto |
| `GET /v1/veiculos/{id}/previsoes?em=` | Próximos pontos de um veículo |
| `GET /v1/veiculos?servico=371&em=` | Onde está cada ônibus de uma linha |
| `POST /v1/previsoes/lote` | Recebe o CSV de pedidos e devolve o CSV de entrega |
| `GET /v1/eventos?servico=371&em=` | Eventos candidatos de uma linha |
| `GET /v1/linhas/{servico}/intervalos?em=` | Intervalos, comboios e buracos por sentido |
| `GET /v1/pontos/{stop_id}/passagens?servico=&em=` | Quem passou num ponto e com que intervalo |
| `POST /v1/triagens` | Roda o agente de triagem num evento |
| `GET /v1/triagens?pendentes=true` | Fila do operador |
| `POST /v1/triagens/{id}/decisao` | O operador aceita, rejeita ou ajusta |
| `GET /v1/decisoes.csv` | Decisões no formato de entrega |
| `POST /v1/agente/conversa` | Conversa com o agente do passageiro, sem WhatsApp |
| `GET /v1/saude` | Estado do serviço e janelas de dados |

Sem Docker, com Python 3.11:

```bash
python3.11 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
RELOGIO_INICIAL=2026-01-03T14:10:00Z .venv/bin/uvicorn api.app:app --reload
.venv/bin/python -m pytest
```

## O que veio pronto

- **Dados:** GPS, GTFS, chegadas observadas e pedidos fornecidos pela organização, com origem na SMTR, Prefeitura do Rio de Janeiro. Não estão no repositório, exceto as tabelas derivadas em `data/`.
- **Medição:** a nota segue o `avaliar_previsao.py` da organização, usado para conferência.
- **Bibliotecas:** FastAPI, Uvicorn, DuckDB, NumPy e o SDK da Anthropic. Para testes, pytest e httpx.

Todo o código deste repositório foi escrito no dia 28/11/2026, depois das 10h.

## Deploy

**<https://busaoai.digitalnvm.com>**

O serviço roda em replay: reproduz o GPS da SMTR dos sábados dos casos, e o horário simulado aparece em toda tela e em toda resposta.

### Exemplo para testar

**1. Previsão de chegada.** Abra <https://busaoai.digitalnvm.com/docs>, vá em `POST /v1/previsoes`, clique em "Try it out" e envie:

```json
{
  "feita_em": "2026-01-03T14:10:00Z",
  "id_veiculo": "SA-00001",
  "stop_ids": ["3065O00003C0", "3065O00004C0", "3065O00005C0"]
}
```

A resposta traz a chegada prevista em cada ponto: 14:10:29, 14:11:09 e 14:12:03 (UTC). São as três primeiras linhas de `entregas/previsoes-caso-adicional.csv`. Troque `feita_em` e a resposta muda, porque a conta é refeita a cada chamada.

**2. Conversa com o agente do passageiro.** Abra <https://busaoai.digitalnvm.com/chat> e escreva, por exemplo, `Quando passa o 371 na Praça Seca?`. A resposta traz o ponto, o sentido e os minutos que faltam, calculados no horário simulado do replay. É o mesmo agente que atende no WhatsApp.

**3. Eventos e triagem.** Abra <https://busaoai.digitalnvm.com/operador>:

1. No campo "Número da linha", digite `371` e clique em "Ver linha". Aparecem os intervalos por sentido e os eventos detectados.
2. Na "Fila de triagem" estão os alertas que o agente já investigou. Clique em "consultas do agente" para ver o que ele consultou antes de recomendar.
3. Para decidir um alerta (aceitar, ajustar ou rejeitar), é preciso o token do operador, enviado aos jurados por canal privado.

### Como o deploy funciona

Um push na branch `production` roda os testes no GitHub Actions e, se passarem, atualiza o servidor. Os arquivos estão em [deploy/](deploy/) e em [.github/workflows/deploy.yml](.github/workflows/deploy.yml).

## Vídeo demo

Pendente.
