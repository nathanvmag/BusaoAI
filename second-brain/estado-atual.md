# Estado atual

Onde o código está em relação ao [plano por fases](plano-fases.md), às 13h40 de 28/11. O plano foi escrito antes de boa parte disto existir, então vários itens das fases 0 a 2 já estão prontos.

Tudo abaixo está no `main`. São 295 testes passando.

## O que falta para a entrega valer

| Item | Situação |
| --- | --- |
| Deploy público | **No ar** em <https://busaoai.digitalnvm.com>, com HTTPS e publicação automática pela branch `production` |
| Código no `main` | Pronto |
| Link do deploy e exemplo de teste no README | Depende do deploy |
| Formulário de entrega até 17h30 | Depende do deploy |

## Fase 0: fundação

| Item do plano | Situação |
| --- | --- |
| FastAPI com `/v1/saude` e Dockerfile | Pronto. A imagem sobe com 143 MB de memória |
| Deploy | **Falta** |
| WhatsApp respondendo | Webhook da Cloud API da Meta pronto, em eco. O plano citava o sandbox da Twilio; o que existe é a Meta |
| Chave do Claude funcionando | Testada: o agente de triagem rodou com `claude-sonnet-5-5` |
| Esqueleto do README | Pronto, com os campos obrigatórios. Faltam deploy e vídeo |
| Nome, lema e cores | Nome "Busão", provisório. Lema e cores em aberto |

## Fase 1: obrigatório e passageiro

| Item do plano | Situação |
| --- | --- |
| Tabelas do GTFS | Pronto: 961 traçados, 494 linhas |
| `prever()` | Pronto, **já com os tempos por trecho**: 77,4% dentro de 2 minutos fora da amostra |
| Rota `/v1/previsoes` | Pronto, com `em`, mais lote, por veículo e por ponto |
| CSVs de previsão | Prontos e conferidos: 42.480 e 226 pedidos. A API devolve os mesmos números |
| "Há X minutos" | A idade do GPS já vem nas respostas (`ultimo_gps`) |
| Coletor ao vivo | **Falta.** Existe o cliente da API (`nucleo/aovivo.py`), mas nada grava em `posicoes` |
| Agente do passageiro | Pronto no WhatsApp e em `POST /v1/agente/conversa`, com seis ferramentas, incluindo linhas entre uma origem e um destino |
| Linha e ponto favoritos, assinaturas | **Falta** |

## Fase 2: eventos, triagem e operador

| Item do plano | Situação |
| --- | --- |
| Detector por regras | Pronto: comboio, buraco, desvio e atraso. Roda no replay; ao vivo depende do coletor |
| Agente de triagem | Pronto, com sete ferramentas. Rodou de verdade em 10 eventos da linha 371 |
| `consultar_chuva`, `consultar_feriado`, `consultar_incidentes` | **Falta.** Só fazem sentido com dados ao vivo |
| Tela do operador | Pronto, em `/operador` |
| `decisoes.csv` | A rota existe. **Falta uma pessoa decidir** os 10 alertas que estão na fila |
| Aviso aos assinantes, linha alternativa, "hora de sair de casa", denúncia | **Falta** |

## Riscos para quem for continuar

- **A API ao vivo da SMTR falhou hoje.** Por volta das 13h, devolveu erro 500 em 24 de 26 minutos. O coletor ao vivo precisa tolerar isso, e a demo não pode depender dele.
- **Ao vivo, menos da metade dos registros traz traçado válido** (43,9%, contra 78% nos arquivos). Sem ligar o veículo ao roteiro pela linha e pela posição, boa parte da frota fica sem previsão por trecho.
- **O replay é aceito pelas regras** e é o caminho seguro para o jurado testar, desde que o horário simulado apareça na tela.
- **As tabelas de `data/modelo` e `data/replay` precisam ficar no Git.** O `.gitignore` do `main` ignorava `data/` inteira; isso foi ajustado no merge.

## Quem está onde

| Branch | O que tem |
| --- | --- |
| `main` | Tudo: previsão, detector, agente de triagem, painel do operador e agente do passageiro no WhatsApp |
| `feat/previsao-api` | Igual ao `main` |
| `feat/whatsapp-webhook` | Já incorporado |
| `feat/whatsapp-agente` | Incorporado ao `main` às 13h40. A pasta daquela sessão ainda tem as mesmas mudanças sem commit |

## Como as peças se ligam (16h25)

A página do mapa, o agente do passageiro e o painel do operador usam os mesmos dados, no mesmo SQLite.

| De | Para | O que acontece |
| --- | --- | --- |
| Conversa (WhatsApp ou `/chat`) | Página do mapa | Quando a pessoa pergunta de uma linha ou passa a acompanhá-la, a resposta termina com o link `/minhas-linhas/<token>?linha=371`. Quem monta o link é o código (`_link_do_mapa`), não o modelo. O token é aleatório e não contém o telefone |
| Página do mapa | Conversa | Acompanhar ou remover uma linha na página grava nas mesmas assinaturas (`api/assinaturas.py`). O agente já responde com a lista nova |
| Conversa | Relógio da página | A página consulta ônibus e previsões no relógio simulado da conversa (`em`), inclusive quando ele anda em 2x, 5x ou 10x. Sem conversa, vale o relógio do serviço |
| WhatsApp | Relógio próprio | Cada número ganha o seu relógio simulado na primeira mensagem (sábado 03/01, a partir das 10:05, ou `WHATSAPP_DIA_REPLAY`). Ele anda em 1x quando a pessoa acompanha uma linha num ponto. A previsão não vira mensagem a cada 2 minutos: fica atualizando no mapa da pessoa |
| Operador | Página do mapa | Aviso aceito ou ajustado aparece no mapa e na lista de quem acompanha a linha, em até 15 segundos |
| Assinaturas | Operador | Cada alerta da fila mostra quantas pessoas acompanham a linha, por canal (`/v1/linhas/{linha}/assinantes`), e um atalho para ver a linha no mapa do passageiro |

| Rota planejada na conversa | Página do mapa | Quando o agente recomenda uma rota (embarque e descida), ela fica guardada. A página abre com o trecho destacado, o caminho a pé até o embarque (com a localização ligada), a tarifa e os dois ônibus que chegam primeiro no ponto, com metros e minutos |

A tarifa é um valor de referência (`TARIFA_ONIBUS`, padrão R$ 4,70), não vem dos dados da SMTR. Confirmar o valor antes do pitch.

O link de demonstração é `/minhas-linhas/demo`. Ele é compartilhado por todos os visitantes e volta para as linhas 371 e 629 quando fica vazio.

A página segue a identidade do painel do operador: paleta da Prefeitura, logo do Busão AÍ e o triângulo no canto. O `URL_PUBLICA` define o endereço que vai nos links; o padrão é o do deploy.
