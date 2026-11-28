# Plano até as 17h

Escrito às 13h55 de 28/11. Junta o plano de produto do Daniel ([plano-fases.md](plano-fases.md) e [agente.md](agente.md)) com o que já está no `main`. Às 17h o código para; o formulário fecha às 17h30.

O nome do app é **Busão AÍ**.

## O que já funciona e não se mexe

Está tudo no `main`, com 295 testes passando.

| Parte | Situação |
| --- | --- |
| Previsão de chegada | 77,4% dentro de 2 minutos num dia fora do treino. API igual aos CSVs nos 42.706 pedidos |
| Detector de eventos | Comboio, buraco, desvio e atraso. Intervalos batem com os guias da organização |
| Agente investigador (triagem) | Sete ferramentas. Rodou de verdade em 10 eventos, por cerca de US$ 0,02 cada |
| Painel do operador | `/operador`, com fila, rastro do agente e decisão |
| Agente do passageiro | WhatsApp (Meta) e `POST /v1/agente/conversa`, com seis ferramentas |
| Docker | A imagem sobe e responde |

## O que falta, em ordem de valor

| # | Item | Por quê | Tempo |
| --- | --- | --- | --- |
| 1 | **Deploy público com HTTPS** | Sem ele a entrega é desclassificada. O webhook da Meta também exige HTTPS | 45 min |
| 2 | **Decidir os alertas no painel** | Sem decisão humana não há `decisoes.csv` nem nota alta em Fluxo Agêntico | 15 min |
| 3 | **Tela do passageiro na web** | É o caminho de teste do jurado. O WhatsApp não pode ser o único | 40 min |
| 4 | **Ciclo completo: acompanhar linha → aviso aprovado chega** | É a demo do Daniel: mostra os três níveis numa história só | 50 min |
| 5 | **Denúncia de "passou direto"** | Segundo tipo de caso do investigador e reserva da demo | 35 min |
| 6 | **Pitch, slides e ensaio** | Apresentação vale 10 pontos, com corte seco aos 6 minutos | 2 h, em paralelo |
| 7 | README final, vídeo e media kit | README é obrigatório; vídeo e media kit, se der tempo | 30 min |

## Pronto quando

A divisão por pessoa fica para depois. Cada item da lista acima conta como pronto quando:

| # | Item | Pronto quando |
| --- | --- | --- |
| 1 | Deploy público com HTTPS | O link abre no celular de alguém de fora, `/v1/saude` mostra `pronto_para_prever: true` e o painel `/operador` carrega |
| 2 | Decisões do operador | `GET /v1/decisoes.csv` traz as 10 linhas e o arquivo está em `entregas/decisoes.csv` |
| 3 | Tela do passageiro na web | Alguém que nunca viu o projeto pergunta "quando chega o 371?" e recebe a previsão sem ler instrução. Funciona no celular e mostra o horário simulado |
| 4 | Acompanhar uma linha | Pedir, conferir a lista e remover funcionam na web e no WhatsApp |
| 5 | Aviso aprovado chega a quem acompanha | Aprovar no painel faz o aviso aparecer na tela do passageiro em poucos segundos |
| 6 | Denúncia de "passou direto" | Uma denúncia feita na conversa aparece na fila do operador com as passagens encontradas. Nunca vira aviso ao público |
| 7 | README final | Tem o link do deploy e o exemplo de teste passo a passo |
| 8 | Pitch | Três ensaios cronometrados abaixo de 6 minutos |

## Marcos

| Hora | O que tem de estar pronto |
| --- | --- |
| **14h30** | Deploy no ar com o que há no `main`. **Primeira entrega no formulário** |
| 14h30 | Os 10 alertas da fila decididos; `decisoes.csv` em `entregas/` |
| 15h00 | Roteiro do pitch escrito, com os números |
| **15h15** | Tela do passageiro no ar: o jurado pergunta e recebe previsão |
| 15h30 | Acompanhar e deixar de acompanhar uma linha funcionando |
| **16h15** | Ciclo completo no deploy: evento → investigador → operador aprova → aviso chega |
| 16h15 | Slides prontos |
| 16h40 | **Último merge.** Denúncia entra só se já estiver testada |
| 16h40 a 17h | Testar o fluxo do README num celular de fora do time. README e formulário |
| **17h00** | **Código parado. Entrega final no formulário** |
| 17h a 18h30 | Três ensaios cronometrados do pitch |

## Como trabalhar em paralelo sem quebrar

1. Antes de começar: `git pull` no `main` e criar o branch da trilha.
2. Commits pequenos. Rodar `python -m pytest` antes de cada envio.
3. Juntar no `main` nos marcos, não no fim. Três janelas: 15h, 16h e 16h40.
4. Não reescrever arquivo de outra trilha. Se precisar, pedir ao dono.
5. Às 16h40 só entra o que está testado. O resto vira "próximos passos" no pitch.

## O que entra do plano do Daniel

| Ideia | Decisão |
| --- | --- |
| Dois agentes com ferramentas compartilhadas | **Já é assim**: investigador e passageiro |
| Operador decide o que vai ao público | **Já é assim**, no painel |
| Acompanhar linha e receber o aviso aprovado | **Entra** (item 4) |
| Denúncia de "passou direto" como caso do investigador | **Entra se der** (item 5) |
| Concordância medida sem o operador ver a recomendação | **Entra se der**: decidir uns 10 casos às cegas e mostrar os dois números |
| Linha alternativa junto do aviso | **Entra se der**: o agente do passageiro já sabe as linhas entre dois pontos |
| Trânsito e incidentes (TomTom), chuva, feriado | **Fora de hoje.** Só valem com dados ao vivo, e o replay tem as datas trocadas |
| Coletor ao vivo da SMTR | **Fora de hoje.** A API falhou em 24 de 26 minutos às 13h |
| "Hora de sair de casa", mapa, MCP, modo PCD | **Fora de hoje.** Vão para "próximos passos" |

## A demo, em replay

O replay é aceito pelas regras, desde que o horário simulado apareça na tela.

1. O jurado abre a tela do passageiro e pergunta quando chega o 371 num ponto. A resposta traz os minutos e a idade do GPS.
2. Ele pede para acompanhar a linha.
3. No painel do operador, aparece um buraco de intervalo na 371. O investigador apura e recomenda avisar, com o rastro das consultas.
4. O jurado, no papel de operador, aceita ou ajusta o texto.
5. O aviso aprovado aparece para quem acompanha a linha.

Reserva: se o item 4 da lista não ficar pronto, a demo para no passo 4 e mostra o `decisoes.csv`.

## Riscos

- **WhatsApp com número de teste.** Pelo que se sabe da Cloud API em modo de teste, o número só envia para telefones cadastrados no painel da Meta. O jurado pode não receber. Por isso a tela web é o caminho oficial de teste; o WhatsApp entra na demo com um celular do time.
- **Deploy.** HTTPS, porta e variáveis costumam dar um ou dois tropeços. É o primeiro item por isso.
- **API ao vivo instável.** Nada na demo depende dela.
- **Gasto do agente.** O deploy fica público. Manter `TRIAGENS_POR_HORA` e `AGENTE_RESPOSTAS_POR_HORA`, e definir `OPERADOR_TOKEN`.

## Pitch de 6 minutos

Corte seco aos 6 minutos. Demo ao vivo vale mais que slide; demo gravada escondendo problema vale nota 2.

| Tempo | O que mostrar |
| --- | --- |
| 0:00 a 0:40 | A dor: 3 milhões de passageiros por dia, e no ponto ninguém sabe quando o ônibus chega |
| 0:40 a 3:40 | A demo acima, ao vivo, no deploy |
| 3:40 a 4:40 | Os números: de 41% para 77% dentro de 2 minutos, medido num dia que o sistema nunca viu; 295 testes; a API devolve o mesmo que os CSVs |
| 4:40 a 5:30 | Como funciona: o código calcula, o agente investiga e uma pessoa decide. Cada decisão tem rastro |
| 5:30 a 6:00 | Honestidade: o que está pronto hoje e o que vem depois (ao vivo, trânsito, trajeto com baldeação) |

## Media kit, se der tempo

Nome **Busão AÍ**, um lema, duas ou três cores, um logo simples e uma imagem de capa. Decidir uma vez e não voltar.

## O que não fazer hoje

- Melhorar a previsão. Subir de 77% para 80% rende menos que qualquer item da lista.
- Trocar a stack ou reescrever o que funciona.
- Depender do WhatsApp ou da API ao vivo para o jurado testar.
