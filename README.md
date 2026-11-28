# Busão AÍ · Monitor Inteligente da Mobilidade

**Quando o ônibus chega, o que está errado na linha e quem decide o que avisar ao passageiro.**

Builders Day Rio, 28/11/2026 · Trilha Prefeitura do Rio

**Deploy: <https://busaoai.digitalnvm.com>**

| Para ver | Onde | Leva |
| --- | --- | --- |
| O passageiro perguntando e recebendo o mapa | [/chat](https://busaoai.digitalnvm.com/chat) | 1 min |
| O mapa ao vivo das linhas acompanhadas | [/minhas-linhas/demo](https://busaoai.digitalnvm.com/minhas-linhas/demo) | 30 s |
| O operador decidindo os alertas do agente | [/operador](https://busaoai.digitalnvm.com/operador) | 2 min |
| A previsão de chegada, direto na API | [/docs](https://busaoai.digitalnvm.com/docs) | 1 min |

## Time

- **Nome do time e do app:** Busão AÍ
- **Integrantes:** Daniel ([@danilevas](https://github.com/danilevas)), Nathan ([@nathanvmag](https://github.com/nathanvmag)), Nathasha ([@astronatasha](https://github.com/astronatasha)) e Vic ([@Victornrib](https://github.com/Victornrib))
- **Trilha:** Prefeitura do Rio, "Monitor Inteligente da Mobilidade"

## Problema

Cerca de 3 milhões de pessoas usam por dia os ônibus municipais do Rio. No ponto, ninguém sabe quando o próximo chega. A SMTR publica o planejado (GTFS) e recebe a posição de cada veículo por GPS, mas as duas coisas não são cruzadas em tempo real.

Do outro lado, quem opera o serviço não tem como olhar 494 linhas ao mesmo tempo. Dois ônibus colados, um buraco de 25 minutos ou um desvio passam despercebidos, e o passageiro só descobre esperando.

**Quem tem a dor.** O passageiro no ponto e o servidor da operação que acompanha as linhas.

**Como resolvem hoje.** O passageiro vai para o ponto e espera, ou consulta um horário planejado que não sabe onde o ônibus está de verdade. O operador olha linha por linha e só fica sabendo de um problema quando alguém reclama.

**Quanto custa.** O custo é tempo. Como conta ilustrativa: se cada um dos 3 milhões de passageiros esperasse 5 minutos a menos por dia, seriam 250 mil horas devolvidas à cidade por dia. Para a operação, o custo é o alerta que chega tarde ou não chega.

## Resumo

O Busão AÍ atende os dois usuários da trilha com os mesmos dados:

- **O cidadão** pergunta pelo WhatsApp, em texto ou áudio, quando passa o ônibus ou como ir de um lugar a outro. A resposta vem com o horário previsto e um link para o mapa ao vivo, que abre com a viagem pronta, os dois ônibus mais próximos e os minutos que faltam. Ele pode acompanhar uma linha e passa a receber os avisos dela.
- **O servidor que opera** vê no painel os intervalos de cada linha e os eventos detectados. Um agente investiga cada evento e recomenda avisar ou não. **Nenhum aviso sai sem uma pessoa aceitar, ajustar ou rejeitar.**

```mermaid
flowchart LR
  GPS["GPS da SMTR<br/>replay com horário simulado"] --> PREV["Previsão por trecho<br/>código, sem caixa-preta"]
  GTFS["GTFS<br/>linhas, traçados e pontos"] --> PREV
  PREV --> DET["Detector por regras<br/>comboio, buraco, desvio, atraso"]
  DET --> TRI["Agente de triagem<br/>Claude com 7 ferramentas"]
  TRI --> OP["Operador humano<br/>aceita, ajusta ou rejeita"]
  OP --> AVISO["Aviso aprovado"]
  PREV --> PAX["Agente do passageiro<br/>WhatsApp e /chat"]
  PAX --> MAPA["Mapa ao vivo<br/>/minhas-linhas"]
  AVISO --> PAX
  AVISO --> MAPA
  PREV --> MCP["Servidor MCP<br/>para a IA de qualquer pessoa"]
```

## Deploy: exemplo para o jurado testar

**<https://busaoai.digitalnvm.com>**

O serviço roda em **replay**: reproduz o GPS da SMTR dos sábados dos casos, e o **horário simulado aparece em toda tela e em toda resposta**. Nenhum resultado é fixo no código: cada chamada refaz a conta para o instante pedido.

### 1. Passageiro: pergunta, resposta e mapa

Abra <https://busaoai.digitalnvm.com/chat>, escolha um sábado e escreva:

```text
quero ir de Copacabana para a Central, como eu vou?
```

A resposta traz a linha, o ponto de embarque, o horário em que o ônibus passa, o tempo de viagem e a hora de chegada. A última linha é o link do **mapa ao vivo**. Abra o link:

- o trecho da viagem vem destacado, com "Embarque" e "Descida";
- os dois ônibus que chegam primeiro aparecem com os minutos que faltam e a distância até o ponto;
- o cartão mostra o total da viagem (tarifa de referência);
- o relógio da página é o da sua conversa.

Depois escreva `acompanha o 100 pra mim no ponto Siqueira Campos`. O relógio simulado começa a andar e os ônibus se movem no mapa.

É o mesmo agente que atende no WhatsApp. O número do WhatsApp é de teste da Meta e só entrega para telefones cadastrados, por isso o `/chat` é o caminho para quem está de fora.

### 2. Operador: do evento à decisão

Abra <https://busaoai.digitalnvm.com/operador>:

1. Em "Número da linha", digite `371` e clique em "Ver linha". Aparecem os intervalos por sentido, com comboios e buracos marcados na linha do tempo.
2. Em "Eventos detectados", cada evento traz a evidência. O botão "Triar com o agente" manda o evento para investigação.
3. Na "Fila de triagem", cada alerta mostra a recomendação, a justificativa, **as consultas que o agente fez** e quantas pessoas acompanham a linha.
4. Aceitar, ajustar ou rejeitar exige o token do operador, enviado aos jurados por canal privado. Um aviso aprovado chega à conversa e ao mapa de quem acompanha a linha em até 15 segundos.

### 3. Previsão de chegada, direto na API

Abra <https://busaoai.digitalnvm.com/docs>, vá em `POST /v1/previsoes`, clique em "Try it out" e envie:

```json
{
  "feita_em": "2026-01-03T14:10:00Z",
  "id_veiculo": "SA-00001",
  "stop_ids": ["3065O00003C0", "3065O00004C0", "3065O00005C0"]
}
```

A resposta traz a chegada prevista em cada ponto: 14:10:29, 14:11:09 e 14:12:03 (UTC). São as três primeiras linhas de [entregas/previsoes-caso-adicional.csv](entregas/previsoes-caso-adicional.csv). Troque `feita_em` e a resposta muda.

### 4. Na sua própria IA (MCP)

```bash
claude mcp add --transport http busao-ai https://busaoai.digitalnvm.com/mcp
```

Depois pergunte à sua IA: "quando passa o 371 no Maracanã?". Funciona em qualquer cliente MCP.

## O desafio, nível por nível

| Nível | Meta da Prefeitura | O que entregamos | Resultado medido |
| --- | --- | --- | --- |
| **1. Previsão de chegada** | Erro de até 2 min em 90% dos casos | Previsão por trecho, no deploy e em CSV | **77,4%** dentro de 2 min, em 64.184 pedidos de 308 linhas, num dia que o modelo nunca viu |
| **2. Detector de eventos** | Alerta em até 2 min, com evidência | Regras para comboio, buraco, desvio e atraso | 861 eventos nos dois sábados, cada um com evidência e confiança |
| **3. Agente de triagem** | Outro modelo avalia, um operador decide | Agente com 7 ferramentas, fila do operador e registro das decisões | 10 eventos reais triados: 7 "avisar" e 3 "não avisar", com 4 ou 5 consultas cada |

### Nível 1 em números

| Medida | Resultado |
| --- | --- |
| Nossa previsão, rede inteira, dia fora do treino | **77,4%** |
| Nossa previsão, cinco exemplos da organização | **78,2%** |
| Regra de bolso da organização (1,3 min por ponto) | 46,0% |
| Linha de base da organização | 41,4% |
| Meta da Prefeitura | 90% |

Ainda não batemos a meta de 90%, e dizemos isso aqui. Ficamos 31 pontos acima da melhor referência da organização, com um método que qualquer servidor consegue auditar. A nota dos casos de entrega fica com os jurados; os números acima são de um sábado do histórico que não entrou no treino. Método e limites em [second-brain/validacao.md](second-brain/validacao.md).

Arquivos de entrega:

- [entregas/previsoes-caso-principal.csv](entregas/previsoes-caso-principal.csv): 42.480 pedidos, nenhum em branco
- [entregas/previsoes-caso-adicional.csv](entregas/previsoes-caso-adicional.csv): 226 pedidos
- [entregas/eventos.csv](entregas/eventos.csv): 861 eventos
- `decisoes.csv`: gerado ao vivo em [/v1/decisoes.csv](https://busaoai.digitalnvm.com/v1/decisoes.csv), com as decisões que o operador registra no painel

## Arquitetura e abordagem: como os agentes atuam

São dois agentes, com papéis e limites diferentes. O detector é feito de **regras**; a triagem usa um **modelo de linguagem** (`claude-sonnet-5-5`). São avaliadores diferentes, como a Prefeitura pede.

### Agente de triagem (para o operador)

Recebe um evento do detector e investiga antes de opinar. Tem sete ferramentas: intervalos da linha, passagens no ponto, frota em circulação, previsão, trajeto, roteiro e **decisões anteriores do operador**. Com elas, ele confere se o comboio é real, se o buraco já fechou e como o operador decidiu casos parecidos.

- **Só vê o passado.** As ferramentas ficam presas à linha do evento e ao instante dele. O agente não enxerga nada depois da hora do evento.
- **Saída estruturada.** Recomendação, confiança, justificativa e texto sugerido para o passageiro, validados por esquema.
- **Rastro completo.** Cada consulta, com entrada e saída, fica gravada e aparece no painel. O operador vê por que o agente recomendou.
- **Custo à vista.** Tokens e gasto de cada triagem aparecem no painel (cerca de US$ 0,02 por evento).
- **A pessoa decide.** O operador aceita, ajusta o texto ou rejeita. Só então a decisão é gravada, o aviso é publicado e a concordância entre agente e operador é atualizada.

### Agente do passageiro (para o cidadão)

Atende pelo WhatsApp (Cloud API da Meta) e pelo `/chat`. Usa as ferramentas sobre a mesma API de previsão: planejar viagem entre dois lugares, buscar pontos por nome ou localização, próximos ônibus num ponto, ônibus de uma linha, previsão para quem já está no ônibus, buscar linhas e gerenciar as linhas acompanhadas.

- **Nenhum número inventado.** Todo horário, minuto e número de ônibus vem de uma ferramenta. Sem dado, ele diz que não há dado.
- **O código monta o que é sensível.** O link do mapa e a identidade da pessoa nunca são escolhidos pelo modelo. O link usa um token aleatório, sem o telefone.
- **Áudio.** Aceita mensagem de voz e responde em nota de voz quando a pessoa pede.
- **Informação não é alerta.** "Quando passa?" o agente responde sozinho. "Há um problema na linha" só chega depois de uma pessoa aprovar.

### Onde está a revisão humana

| Passo | Quem faz |
| --- | --- |
| Detectar o evento | Código (regras) |
| Investigar e recomendar | Agente de triagem |
| Aceitar, ajustar ou rejeitar | **Operador humano** |
| Entregar o aviso a quem acompanha a linha | Código, só depois da decisão |

## Como a previsão é feita

1. Os pontos pedidos são localizados num traçado da linha, na ordem do trajeto.
2. O último GPS do veículo é projetado nesse traçado, para saber quanto do trecho atual falta.
3. A chegada soma o tempo típico de cada trecho à frente: a mediana do que os ônibus levaram naquele trecho em três sábados do histórico.
4. Trecho sem histórico usa o tempo planejado do GTFS, corrigido. Sem nada, vale 1,3 minuto por ponto. Nenhum pedido fica em branco.

Só entra na conta o GPS medido antes do instante da previsão e recebido em um minuto anterior a ele, como manda o desafio. O modelo aprende por linha e por trecho, nunca por veículo.

Escolhemos código em vez de aprendizado de máquina de propósito: cada previsão diz de onde veio (`trechos`, `planejado` ou `regra`), roda em milissegundos e pode ser conferida à mão.

## Arquitetura: o serviço por dentro

Um serviço Python só, em Docker, com os dados em Parquet lidos pelo DuckDB e o estado (triagens, decisões, assinaturas e avisos) em SQLite.

| Pasta | Papel |
| --- | --- |
| `preparo/` | Transforma os dados brutos nas tabelas: roteiro, tempos por trecho e GPS do replay |
| `nucleo/` | A previsão, as passagens e o detector. Uma função só atende o CSV e a API |
| `agente/` | Agente de triagem: ferramentas, laço e registro das decisões |
| `api/` | Rotas HTTP (FastAPI), agente do passageiro, WhatsApp, páginas e servidor MCP |
| `scripts/` | Geração das entregas e validação |
| `data/modelo/`, `data/replay/` | Tabelas Parquet que o serviço lê |
| `tests/` | 455 testes automáticos |
| `deploy/` | Serviço, proxy e script de publicação |
| `second-brain/` | Planejamento e decisões do time |

### Engenharia

- **A API e os CSVs usam a mesma função.** Um teste passa os 42.706 pedidos oficiais pela API e compara com os arquivos entregues, linha a linha.
- **Validado contra a organização.** Nosso medidor dá o mesmo resultado que o `avaliar_previsao.py` deles, e as passagens calculadas reproduzem 99,2% das chegadas observadas.
- **Deploy automático.** Um push na branch `production` roda os 455 testes no GitHub Actions e, se passarem, atualiza o servidor. Ver [.github/workflows/deploy.yml](.github/workflows/deploy.yml).
- **Ao vivo com uma chave.** O painel do operador tem a chave **Replay | Ao vivo**, que vale para o serviço inteiro (painel, WhatsApp, MCP e API). O padrão é o replay. Ao vivo, o GPS vem do GTFS-Realtime da Prefeitura, que um coletor consulta a cada 30 s, e o relógio é o de verdade. A previsão, o detector e os agentes não mudam.
  - O feed não traz linha nem traçado: os dois saem do `route_id`, do `direction_id` e do `trip_id`, que batem com o GTFS do roteiro. Cerca de 99% dos ônibus ficam localizados.
  - A troca exige o token do operador e fica gravada.
  - Se o feed cair, o serviço fica sem ônibus e o painel avisa. Ele não volta sozinho ao replay.
  - Pedidos com `em` de mais de 2 horas atrás continuam no replay, então a API do desafio responde igual com a chave em qualquer posição.
- **Cuidados de deploy público.** Teto de triagens e de conversas por hora, decisão do operador protegida por token, telefone mascarado nas rotas e nos registros.

### Rotas principais

| Rota | Para quê |
| --- | --- |
| `POST /v1/previsoes` | Quando um veículo chega a cada ponto de uma lista |
| `POST /v1/previsoes/lote` | Recebe o CSV de pedidos e devolve o CSV de entrega |
| `GET /v1/pontos/{stop_id}/previsoes?em=` | Próximos ônibus a chegar num ponto |
| `GET /v1/veiculos?servico=371&em=` | Onde está cada ônibus de uma linha |
| `GET /v1/linhas/{servico}/intervalos?em=` | Intervalos, comboios e buracos por sentido |
| `GET /v1/eventos?servico=371&em=` | Eventos candidatos de uma linha |
| `POST /v1/triagens` | Roda o agente de triagem num evento |
| `POST /v1/triagens/{id}/decisao` | O operador aceita, rejeita ou ajusta |
| `GET /v1/decisoes.csv` | Decisões no formato de entrega |
| `POST /v1/agente/conversa` | Conversa com o agente do passageiro, sem WhatsApp |
| `GET /v1/minhas-linhas/{token}` | Linhas acompanhadas, avisos e relógio da pessoa |
| `GET /v1/saude` | Estado do serviço e janelas de dados |
| `GET /v1/fonte`, `POST /v1/fonte` | A chave replay ou ao vivo e a saúde do feed; trocar exige o token do operador |

## Limites que conhecemos

- **Previsão abaixo da meta.** 77,4% contra os 90% da Prefeitura.
- **Ao vivo acerta menos que o replay.** Com o GTFS-Realtime da Prefeitura (sábado, 17h14), a previsão acertou 68,5% dentro de 2 minutos, em 16.314 pedidos de 296 linhas, contra 33,8% da regra de bolso. Metade dos trechos rodados ao vivo não tem tempo aprendido no histórico e usa o planejado do GTFS. Detalhes em [second-brain/validacao.md](second-brain/validacao.md). A API centralizada de frota da SMTR estava fora do ar, por isso o ao vivo usa o GTFS-Realtime.
- **"Viagem que não saiu" não é detectada.** Os outros quatro tipos são.
- **Evento é candidato, não fato.** Os dados não trazem cancelamento nem desvio confirmado; por isso a decisão é de uma pessoa.
- **Só rota direta.** O agente do passageiro ainda não planeja baldeação.
- **Tarifa de referência.** O total da viagem no mapa usa um valor configurável, que não vem dos dados da SMTR.
- **WhatsApp com número de teste.** Só entrega para telefones cadastrados no painel da Meta.

## O que veio pronto

- **Dados:** GPS, GTFS, chegadas observadas e pedidos fornecidos pela organização, com origem na SMTR, Prefeitura do Rio de Janeiro. Não estão no repositório, exceto as tabelas derivadas em `data/`.
- **Medição:** a nota segue o `avaliar_previsao.py` da organização, usado para conferência.
- **Bibliotecas:** FastAPI, Uvicorn, DuckDB, NumPy, o SDK da Anthropic e o SDK de MCP. No mapa, Leaflet e OpenStreetMap. Para testes, pytest e httpx.
- **Identidade visual:** paleta do manual de marca da Prefeitura do Rio.

Todo o código deste repositório foi escrito no dia 28/11/2026, depois das 10h.

## Como a IA foi usada para construir

O código, os testes e a documentação foram escritos no dia do evento com o Claude Code, cada integrante com a sua sessão. O time decidiu o escopo, revisou e validou. As decisões estão registradas em [second-brain/](second-brain/).

## Rodar localmente

```bash
docker compose up --build
```

Abra <http://localhost:8000> para a página inicial, <http://localhost:8000/operador> para o painel e <http://localhost:8000/docs> para testar as rotas.

Sem Docker, com Python 3.11:

```bash
python3.11 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
RELOGIO_INICIAL=2026-01-03T14:10:00Z .venv/bin/uvicorn api.app:app --reload
.venv/bin/python -m pytest
```

Os agentes precisam de `ANTHROPIC_API_KEY`. As demais variáveis estão em [.env.example](.env.example).

## Vídeo demo

Pendente.

---

Fonte dos dados: SMTR, Prefeitura do Rio de Janeiro.
