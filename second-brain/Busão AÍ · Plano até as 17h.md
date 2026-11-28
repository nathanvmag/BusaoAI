# Busão AÍ · Plano até as 17h

Nov 28, 2026 · @Nathan Magalhaes

O deploy público é o item 1: sem ele a entrega é desclassificada. Às 17h o código para e o formulário fecha às 17h30. Seis funcionalidades já estão prontas no `main`, com 295 testes passando, e dez ainda faltam; as duas listas estão detalhadas abaixo. A divisão por pessoa fica para depois.

## Marcos

O que tem de estar pronto em cada horário. Marquem ao concluir.

- [ ] **14h30** · Deploy no ar com o que há no `main` e primeira entrega no formulário
- [ ] **14h30** · Os 10 alertas da fila decididos no painel; `decisoes.csv` em `entregas/`
- [ ] **15h00** · Roteiro do pitch escrito, com os números
- [ ] **15h15** · Tela do passageiro no ar: o jurado pergunta e recebe a previsão
- [ ] **15h30** · Acompanhar e deixar de acompanhar uma linha funcionando
- [ ] **16h15** · Ciclo completo no deploy: evento, investigador, operador aprova, aviso chega
- [ ] **16h15** · Slides prontos
- [ ] **16h40** · Último merge. Só entra o que está testado
- [ ] **16h40 a 17h** · Testar o fluxo do README num celular de fora do time
- [ ] **17h00** · Código parado e entrega final no formulário
- [ ] **17h a 18h30** · Três ensaios cronometrados do pitch

## Funcionalidades que já existem

Seis funcionalidades estão prontas no `main` e não precisam ser refeitas. Todas rodam em replay: o serviço reproduz o GPS dos sábados dos casos, e toda consulta recebe `em`, o horário simulado.

### 1. Previsão de chegada

Diz quando um ônibus chega a cada um dos próximos pontos. É o Nível 1 do desafio.

- **Como funciona:** localiza o ônibus no traçado pelo último GPS e soma o tempo típico de cada trecho à frente. O tempo típico é a mediana de três sábados do histórico. Sem histórico no trecho, usa o tempo planejado do GTFS; sem nada, 1,3 minuto por ponto.
- **Resultado:** 77,4% das previsões dentro de 2 minutos, num dia que ficou fora do cálculo. A linha de base da organização faz 41,4%.
- **Onde:** `POST /v1/previsoes`, `GET /v1/pontos/{ponto}/previsoes`, `GET /v1/veiculos/{id}/previsoes` e os dois CSVs em `entregas/`.
- **Limite:** acima de 10 minutos à frente o acerto cai para 56%.

### 2. Detector de eventos

Acha situações anormais numa linha, com evidência e grau de confiança. É o Nível 2.

- **Comboio:** dois ônibus no mesmo ponto com menos de 2 minutos de diferença.
- **Buraco:** intervalo maior que o dobro da mediana, inclusive o que ainda está aberto.
- **Desvio:** ônibus que estava no traçado, saiu e ficou a mais de 300 m por 3 minutos ou mais.
- **Atraso:** ônibus que levou bem mais que o tempo típico no pedaço que acabou de percorrer.
- **Onde:** `GET /v1/eventos?servico=371` e `entregas/eventos.csv`, com 861 eventos.
- **Limite:** é feito de regras, sem modelo de linguagem. “Viagem que não saiu” não é detectada.

### 3. Agente investigador

Recebe um evento do detector, investiga e recomenda avisar ou não o passageiro. É o Nível 3.

- **Como funciona:** o agente escolhe quais consultas fazer entre sete ferramentas: intervalos da linha, passagens num ponto, frota, previsão, trajeto de um veículo, roteiro e decisões anteriores do operador. Antes de concluir, faz uma consulta que poderia derrubar a própria hipótese.
- **O que entrega:** recomendação, confiança, texto do aviso, justificativa e a marca “precisa de atenção”. Cada consulta fica gravada.
- **Proteções:** não enxerga depois do instante da triagem, faz no máximo 8 consultas e resposta malformada vira erro, nunca decisão.
- **Testado de verdade:** 10 eventos da linha 371, cerca de US$ 0,02 cada, com `claude-sonnet-5-5`.
- **Onde:** `POST /v1/triagens`.

### 4. Painel do operador

É onde uma pessoa decide o que vai ao público.

- **Indicadores:** veículos ativos, quantos têm traçado conhecido, alertas triados, decididos, concordância com o agente e gasto.
- **Por linha:** intervalos por sentido, comboios, buracos e os eventos dos últimos minutos, com o botão de pedir a triagem.
- **Fila:** recomendação do agente, justificativa, texto editável, rastro das consultas e os botões aceitar, ajustar e rejeitar.
- **Onde:** `/operador`. As decisões saem em `GET /v1/decisoes.csv`.

### 5. Agente do passageiro

Conversa com o cidadão e responde com dados da API.

- **O que responde:** quando passa o ônibus num ponto, onde estão os ônibus de uma linha, quais linhas ligam uma origem a um destino, a que horas chega quem já está no ônibus e quais linhas servem um bairro.
- **Localização:** no WhatsApp, a localização compartilhada vira o “onde a pessoa está” da conversa.
- **Onde:** webhook da Meta em `/webhooks/whatsapp` e `POST /v1/agente/conversa`, que funciona sem WhatsApp.
- **Limite:** ainda não foi testado com mensagem real nem com o modelo de verdade.

### 6. Replay com horário simulado

- **O que faz:** todas as rotas aceitam `em` e só enxergam o GPS que existia antes dele. É a regra de corte do desafio aplicada num lugar só.
- **Prova:** um teste passa os 42.706 pedidos oficiais pela API e compara com os CSVs entregues, linha a linha.
- **Onde:** `GET /v1/saude` mostra as janelas de dados e o relógio.

Para ver tudo isso funcionando na máquina:

1. `git pull` no `main` e `docker compose up --build`.
2. Abrir `http://localhost:8000/operador`, digitar a linha 371 e clicar em “Ver linha”.
3. Pedir a triagem de um evento e conferir o rastro do agente na fila.
4. Abrir `http://localhost:8000/docs` para testar a previsão com o exemplo do README.

## Funcionalidades a construir

Dez itens, em ordem de valor. Os quatro primeiros fecham a entrega; os outros só entram se estiverem testados até 16h40.

### 1. Deploy público com HTTPS (45 min)

Sem ele a entrega é desclassificada.

- **O que é:** o serviço rodando no servidor, com Docker Compose, atrás de um endereço HTTPS.
- **Precisa de:** servidor com Docker, um domínio ou subdomínio, as variáveis do `.env` no servidor e um volume para o arquivo das decisões.
- **Pronto quando:** o link abre no celular de alguém de fora, `/v1/saude` mostra `pronto_para_prever: true` e o painel `/operador` carrega.
- **Depois:** primeira entrega no formulário, no mesmo minuto.

### 2. Decisões do operador (15 min)

Sem decisão humana não existe `decisoes.csv`.

- **O que é:** uma pessoa do time abre o painel, escreve o nome e aceita, ajusta ou rejeita cada um dos 10 alertas da fila.
- **Pronto quando:** `GET /v1/decisoes.csv` traz as 10 linhas e o arquivo está em `entregas/decisoes.csv`.
- **Se der:** decidir mais 10 casos sem ver a recomendação do agente, para ter uma concordância que não seja inflada.

### 3. Tela do passageiro na web (40 min)

É o caminho de teste do jurado. O WhatsApp não pode ser o único.

- **O que é:** uma página de conversa, em `/`, ligada ao agente do passageiro por `POST /v1/agente/conversa`.
- **Tem de ter:** campo de mensagem, três perguntas prontas para clicar, o horário simulado visível e a idade do GPS em cada resposta.
- **Funciona no celular**, porque o jurado pode testar por ele.
- **Pronto quando:** alguém que nunca viu o projeto pergunta “quando chega o 371?” e recebe a previsão sem ler instrução.

### 4. Acompanhar uma linha (30 min)

- **O que é:** o passageiro pede “acompanha o 371 pra mim” e o serviço guarda quem acompanha qual linha e em qual ponto. “Para de acompanhar” remove.
- **Como:** uma tabela de assinaturas no mesmo arquivo das decisões e uma ferramenta nova do agente do passageiro, `gerenciar_assinaturas`.
- **Vale na web e no WhatsApp:** a conversa identifica a pessoa pelo telefone ou pelo código da sessão da página.
- **Pronto quando:** pedir, conferir a lista e remover funcionam nas duas entradas.

### 5. Aviso aprovado chega a quem acompanha (30 min)

Fecha o ciclo: é o que liga os três níveis do desafio numa história só.

- **O que é:** quando o operador aceita ou ajusta um alerta com recomendação de avisar, o texto final vai para todos que acompanham aquela linha.
- **Onde aparece:** como mensagem no WhatsApp e numa caixa de avisos na tela do passageiro.
- **Fica registrado:** qual aviso foi para quem e quando.
- **Pronto quando:** aprovar no painel faz o aviso aparecer na tela do passageiro em poucos segundos.

### 6. Denúncia de “passou direto” (35 min, se der)

Segundo tipo de caso do investigador, e reserva da demo.

- **O que é:** o passageiro informa a linha, o ponto e o horário. A denúncia vira um caso, e o investigador confere no GPS se algum ônibus da linha passou pelo ponto naquele horário.
- **O que sai:** `registrar` ou `inconclusiva`, com a evidência. O caso vai para o operador.
- **Cuidados:** nunca vira aviso ao público, e o texto nunca afirma que o motorista errou. O GPS chega a cada 10 a 27 segundos e pode esconder uma parada curta.
- **Pronto quando:** uma denúncia feita na conversa aparece na fila do operador com as passagens encontradas.

### 7. Linha alternativa junto do aviso (20 min, se der)

- **O que é:** o aviso de buraco traz outras linhas que passam no mesmo ponto e quando chegam.
- **Como:** o agente do passageiro já sabe quais linhas ligam dois pontos; é só juntar ao texto.

### 8. README final (20 min)

É obrigatório, e o exemplo de teste decide a nota de Produto.

- **Falta:** o link do deploy, o exemplo de teste passo a passo (o que fazer, qual entrada usar, onde conferir) e o acesso de demonstração do operador.
- **Já tem:** nome, integrantes, trilha, problema, resumo, arquitetura e o que veio pronto.

### 9. Pitch de 6 minutos e slides (2 h, em paralelo)

- **O que é:** roteiro falado, slides de apoio e três ensaios com cronômetro. O corte é seco aos 6 minutos.
- **Regra:** a demo é ao vivo, no deploy. Demo gravada escondendo problema vale nota 2.
- **Estrutura:** está na seção “Demo e pitch”, abaixo.

### 10. Vídeo e media kit (se der)

- **Vídeo:** até 60 segundos, opcional. Não substitui o deploy.
- **Media kit:** o nome Busão AÍ, um lema, duas ou três cores, um logo simples e uma imagem de capa.

## Demo e pitch

A demo roda em replay, com o horário simulado visível na tela, como as regras pedem.

1. O jurado abre a tela do passageiro e pergunta quando chega o 371 num ponto. A resposta traz os minutos e a idade do GPS.
2. Ele pede para acompanhar a linha.
3. No painel do operador aparece um buraco de intervalo na 371. O investigador apura e recomenda avisar, com o rastro das consultas.
4. O jurado, no papel de operador, aceita ou ajusta o texto.
5. O aviso aprovado aparece para quem acompanha a linha.

Se o ciclo completo não ficar pronto, a demo para no passo 4 e mostra o `decisoes.csv`.

| Tempo do pitch | O que mostrar |
| --- | --- |
| 0:00 a 0:40 | A dor: 3 milhões de passageiros por dia, e no ponto ninguém sabe quando o ônibus chega |
| 0:40 a 3:40 | A demo acima, ao vivo, no deploy |
| 3:40 a 4:40 | Os números: de 41% para 77% dentro de 2 minutos, medido num dia que o sistema nunca viu; 295 testes; a API devolve o mesmo que os CSVs |
| 4:40 a 5:30 | Como funciona: o código calcula, o agente investiga e uma pessoa decide. Cada decisão tem rastro |
| 5:30 a 6:00 | O que está pronto hoje e o que vem depois: ao vivo, trânsito, trajeto com baldeação |

## Fica fora de hoje e riscos

Fora de hoje, e vai para “próximos passos” no pitch:

- Trânsito e incidentes da TomTom, chuva e feriado: só valem com dados ao vivo, e o replay tem as datas trocadas.
- Coletor ao vivo da SMTR: a API falhou em 24 de 26 minutos às 13h.
- “Hora de sair de casa”, mapa, MCP e modo PCD.
- Melhorar a previsão: subir de 77% para 80% rende menos que qualquer item da lista.

Riscos:

- **WhatsApp com número de teste.** Em modo de teste, o número da Meta só envia para telefones cadastrados no painel. Confirmar no painel; se for assim, o jurado testa pela web e o WhatsApp entra na demo com um celular do time.
- **Deploy.** HTTPS, porta e variáveis costumam tropeçar. Por isso ele é o primeiro item.
- **Gasto do agente.** O deploy fica público: manter os tetos por hora e definir o `OPERADOR_TOKEN`.
