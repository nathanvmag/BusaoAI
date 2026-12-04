# Busão AÍ · Monitor Inteligente da Mobilidade

**O ônibus do Rio respondendo no WhatsApp, por texto ou por voz. Agentes de IA investigam o que está errado na linha, e uma pessoa da operação decide o que avisar.**

Builders Day Rio, 28/11/2026 · Trilha Prefeitura do Rio

**Deploy: <https://busaoai.digitalnvm.com>**

| Para ver | Onde | Leva |
| --- | --- | --- |
| O passageiro perguntando, por texto ou áudio, e recebendo o mapa | [/chat](https://busaoai.digitalnvm.com/chat) | 1 min |
| O mapa ao vivo das linhas acompanhadas | [/minhas-linhas/demo](https://busaoai.digitalnvm.com/minhas-linhas/demo) | 30 s |
| O operador decidindo os alertas do agente | [/operador](https://busaoai.digitalnvm.com/operador) | 2 min |
| A previsão de chegada, direto na API | [/docs](https://busaoai.digitalnvm.com/docs) | 1 min |
| O feed GTFS-realtime: chegadas previstas, posições e avisos | [/gtfs-rt/trip-updates?formato=json](https://busaoai.digitalnvm.com/gtfs-rt/trip-updates?formato=json) | 30 s |

Código aberto, sob a [licença MIT](LICENSE). Quer ajudar? Veja o [guia de contribuição](CONTRIBUTING.md). *In English: [README.en.md](README.en.md).*

## Time

- **Nome do time e do app:** Busão AÍ
- **Integrantes:** Daniel ([@danilevas](https://github.com/danilevas)), Nathan ([@nathanvmag](https://github.com/nathanvmag)), Nathasha ([@astronatasha](https://github.com/astronatasha)) e Vic ([@Victornrib](https://github.com/Victornrib))
- **Trilha:** Prefeitura do Rio, "Monitor Inteligente da Mobilidade"

## Problema

Cerca de 3 milhões de pessoas usam por dia os ônibus municipais do Rio. No ponto, ninguém sabe quando o próximo chega. A SMTR publica o planejado (GTFS) e recebe a posição de cada veículo por GPS, mas as duas coisas não são cruzadas em tempo real.

E a informação que existe chega mal a quem mais precisa dela. Aplicativo de mapa pede que a pessoa baixe, cadastre, leia letra pequena e toque em botões na rua. Isso deixa de fora quem tem pouca visão, quem lê com dificuldade, quem está com as mãos ocupadas carregando sacola ou criança, e quem tem um celular simples com pouca memória.

Do outro lado, quem opera o serviço não tem como olhar 494 linhas ao mesmo tempo. Dois ônibus colados, um buraco de 25 minutos ou um desvio passam despercebidos, e o passageiro só descobre esperando.

**Quem tem a dor.** O passageiro no ponto, em especial quem não consegue usar bem um aplicativo, e o servidor da operação que acompanha as linhas.

**Como resolvem hoje.** O passageiro vai para o ponto e espera, ou consulta um horário planejado que não sabe onde o ônibus está de verdade. O operador olha linha por linha e só fica sabendo de um problema quando alguém reclama.

**Quanto custa.** O custo é tempo. Como conta ilustrativa: se cada um dos 3 milhões de passageiros esperasse 5 minutos a menos por dia, seriam 250 mil horas devolvidas à cidade por dia. Para a operação, o custo é o alerta que chega tarde ou não chega.

## Resumo

O Busão AÍ atende os dois usuários da trilha com os mesmos dados:

- **O cidadão** conversa pelo WhatsApp, o aplicativo que ele já tem. Pergunta escrevendo ou **mandando uma nota de voz**, e pode pedir a resposta **em áudio**. Recebe quando passa o ônibus, qual pegar e a que horas chega, com um link para o mapa ao vivo. Pode acompanhar uma linha e passa a receber os avisos dela.
- **O servidor que opera** vê no painel os intervalos de cada linha e os eventos detectados. Um agente de IA investiga cada evento e recomenda avisar ou não. **Nenhum aviso sai sem uma pessoa aceitar, ajustar ou rejeitar.**

```text
                  ┌──────────────────────────────┐
                  │   GPS de cada ônibus + GTFS  │
                  │   (dados da SMTR, em replay) │
                  └──────────────┬───────────────┘
                                 ▼
                  ┌──────────────────────────────┐
                  │     Previsão de chegada      │
                  │   (código, sem caixa-preta)  │
                  └───────┬──────────────┬───────┘
                          │              │
        LADO DO CIDADÃO   │              │   LADO DA OPERAÇÃO
                          ▼              ▼
          ┌─────────────────────┐  ┌─────────────────────┐
          │ Agente do passageiro│  │ Detector por regras │
          │   11 ferramentas    │  │ comboio, buraco,    │
          │   texto e voz       │  │ desvio, atraso      │
          └──┬───────────────▲──┘  └──────────┬──────────┘
             │               │                ▼
             ▼               │     ┌─────────────────────┐
   ┌──────────────────┐      │     │ Agente investigador │
   │ Passageiro no    │      │     │   7 ferramentas     │
   │ WhatsApp: texto  │      │     │ tenta se derrubar   │
   │ ou nota de voz   │      │     └──────────┬──────────┘
   └─────────┬────────┘      │                ▼
             │ link do mapa  │     ┌─────────────────────┐
   ┌─────────▼────────┐      │     │      Operador       │
   │ Mapa ao vivo     │      └─────┤ aceita, ajusta ou   │
   │ (link pessoal)   │   aviso    │ rejeita             │
   └──────────────────┘  aprovado  └─────────────────────┘
```

## Acessibilidade: o nosso diferencial

O Busão AÍ foi pensado para quem os aplicativos de transporte deixam de fora. A conversa toda acontece no WhatsApp e **funciona só com a voz**: a pessoa fala, o Busão AÍ entende e responde falando.

### Fala que eu entendo

1. A pessoa manda uma **nota de voz**, do jeito que falaria com alguém no ponto: "quando passa o três sete um aqui?".
2. O servidor baixa o áudio e **transcreve no próprio servidor**, com o Whisper (`faster-whisper`, modelo `small`, em português, com filtro de silêncio). O áudio não vai para nenhum serviço de terceiros para ser transcrito.
3. A transcrição entra na conversa marcada como áudio. O agente sabe que ela pode errar números e nomes e entende pelo contexto: "três sete um" vira a linha **371**. Se ficar ambíguo, ele confirma numa linha.
4. Se o áudio não puder ser entendido, a pessoa recebe uma resposta clara pedindo para repetir ou escrever, e nunca fica sem resposta.

### E responde falando

- Basta pedir: "me responde em áudio", "manda um áudio", "não consigo ler agora". O agente chama a ferramenta `responder_em_audio` depois de fazer as consultas.
- **A fala é escrita para ser ouvida**, não lida: no máximo 4 frases completas, sem emojis, sem negrito, sem setas. O código ainda limpa o que sobrar ("→" vira "sentido").
- A voz é uma **voz neural em português do Brasil** (`pt-BR-AntonioNeural`, pelo edge-tts), e o áudio sai como **nota de voz do WhatsApp** (OGG/Opus). Toca no próprio WhatsApp, no fone, sem abrir nada.
- O texto vai junto. Quem ouve e quem lê recebem a mesma informação.
- Quem pede "me responde sempre em áudio" continua recebendo áudio até pedir para parar.

```text
 Passageiro          Servidor Busão AÍ                         Passageiro
 ──────────          ──────────────────────────────────────    ──────────

 nota de voz   ──►  1. baixa o áudio do WhatsApp
 "quando passa                │
  o três sete                 ▼
  um aqui? me       2. Whisper transcreve, no próprio servidor
  responde em                 │   "[áudio] quando passa o três sete um aqui..."
  áudio"                      ▼
                    3. Agente entende: "três sete um" = linha 371,
                       "aqui" = a localização da conversa
                              │
                              ▼
                    4. Consulta as ferramentas: buscar_pontos,
                       proximos_onibus  (horários vindos do GPS)
                              │
                              ▼
                    5. Escreve a resposta e a fala: curta,
                       sem emojis, feita para ser ouvida
                              │
                              ▼
                    6. Voz neural pt-BR gera a nota de voz   ──►  texto + nota de voz
                       (OGG/Opus, o formato do WhatsApp)          "O próximo 371 passa
                                                                    às 11:20, em 11 min"
```

### O resto também foi feito para ser fácil

| Para quem | O que o Busão AÍ faz |
| --- | --- |
| Quem não quer baixar mais um aplicativo | Tudo acontece no WhatsApp. Não tem cadastro, senha nem instalação |
| Quem não sabe o nome do ponto | Manda a localização com um toque, ou diz o bairro ("tô em Copacabana") |
| Quem lê com dificuldade | Respostas de no máximo 5 linhas, começando pela resposta, com o horário e os minutos que faltam |
| Quem tem pouca visão | Nota de voz de entrada e de saída, e o mapa com plaquinhas grandes, uma por linha |
| Quem está andando | O mapa ao vivo acompanha a localização em tempo real e mostra o ponto mais perto |
| Quem está ajudando outra pessoa | "Minha tia está no Leme e quer vir até mim": o agente planeja a viagem de quem vai fazer o trajeto |
| Quem usa outra IA | O servidor MCP põe as mesmas consultas no Claude, no ChatGPT ou no Cursor |

## Fluxo agêntico, em detalhe

O Busão AÍ tem **dois agentes de IA** (`claude-sonnet-5-5`), cada um com um papel e com limites diferentes. A regra que vale para os dois: **o código calcula, o agente decide o que consultar e o que dizer, e uma pessoa decide o que vai ao público.**

O detector de eventos é feito de **regras**, e quem avalia os eventos é um **modelo de linguagem**. São avaliadores diferentes, como a Prefeitura pede.

### O ciclo completo, do ponto de ônibus à operação

```text
┌─ 1. Passageiro ────────────────────────┐   ◄ INFORMAÇÃO
│ "acompanha o 371 pra mim"              │     o agente responde sozinho
└─────────────────────┬──────────────────┘
                      │
                      ▼
┌─ 2. Agente do passageiro ──────────────┐
│ grava a linha e responde:              │
│ "Pronto, você está acompanhando o 371" │
│ + link do mapa ao vivo                 │
└─────────────────────┬──────────────────┘
                      │
                      ▼ enquanto isso, na operação
┌─ 3. Detector (regras) ─────────────────┐   ◄ INVESTIGAÇÃO
│ vê no GPS um intervalo de 31 min       │     o agente apura antes de opinar
│ na 371 e cria um evento candidato      │
└─────────────────────┬──────────────────┘
                      │
                      ▼
┌─ 4. Agente investigador ───────────────┐
│ consulta, confere e tenta derrubar     │
│ a própria hipótese; recomenda          │
│ "avisar", com o texto e o rastro       │
└─────────────────────┬──────────────────┘
                      │
                      ▼
┌─ 5. Operador ──────────────────────────┐   ◄ DECISÃO
│ lê o rastro das consultas e aceita,    │     só uma pessoa libera o aviso
│ ajusta ou rejeita; a decisão fica      │
│ gravada                                │
└─────────────────────┬──────────────────┘
                      │
                      ▼ aviso aprovado
┌─ 6. Passageiro ────────────────────────┐   ◄ ENTREGA
│ recebe o aviso no WhatsApp             │     o aviso chega a quem acompanha
│ e no mapa ao vivo                      │
└─────────────────────┬──────────────────┘
                      │
                      ▼
┌─ 7. Agente do passageiro ──────────────┐
│ responde as próximas perguntas         │
│ já sabendo do aviso que mandou         │
└────────────────────────────────────────┘
```

### Agente investigador: como ele pensa

Ele recebe um evento do detector e **não aceita o evento como fato**. Os dados de GPS têm ruído, parte dos veículos não informa o traçado, e a falta de registro não prova que um ônibus não passou. A pergunta que decide é: **isso muda a espera de quem está no ponto agora?**

```text
                ┌──────────────────────────────────┐
                │ Evento do detector               │
                │ tipo, linha, ponto e evidência   │
                └────────────────┬─────────────────┘
                                 ▼
                ┌──────────────────────────────────┐
                │ Lê o evento e forma uma hipótese │
                └────────────────┬─────────────────┘
                                 ▼
          ┌──────────────────────────────────────────────┐
          │ Escolhe a consulta que mais esclarece        │◄─────┐
          │  buraco   → intervalos, passagens no ponto   │      │
          │  comboio  → veículos, previsão               │      │
          │  desvio   → trajeto, roteiro                 │      │
          │  qualquer → decisões anteriores do operador  │      │
          └──────────────────────┬───────────────────────┘      │
                                 ▼                              │
                ┌──────────────────────────────────┐            │
                │ Grava a consulta no rastro       │            │
                │ (entrada e saída)                │            │
                └────────────────┬─────────────────┘            │
                                 ▼                              │
                ┌──────────────────────────────────┐   falta    │
                │ A hipótese se sustenta?          ├── dado ────┤
                └────────────────┬─────────────────┘            │
                                 ▼ parece que sim               │
                ┌──────────────────────────────────┐            │
                │ Faz uma consulta que poderia     │  derrubou  │
                │ DERRUBAR a hipótese              ├────────────┘
                │ ex.: já tem ônibus a 2 min?      │
                └────────────────┬─────────────────┘
                                 ▼ não derrubou   (ou chegou a 8 consultas)
                ┌──────────────────────────────────┐
                │ Saída validada: recomendação,    │
                │ confiança, justificativa, texto  │
                │ para o passageiro                │
                └────────────────┬─────────────────┘
                                 ▼
                ┌──────────────────────────────────┐
                │ Fila do operador                 │
                └───┬──────────────┬───────────┬───┘
                    ▼              ▼           ▼
                 aceita      ajusta texto    rejeita
                    └──────┬───────┘           └──► arquivado, sem aviso
                           ▼
                Aviso chega a quem acompanha a linha
                (WhatsApp, mapa ao vivo e conversa)
```

O que garante que ele faz um bom trabalho:

| Proteção | Como funciona |
| --- | --- |
| **Escolhe os passos** | Não é uma sequência fixa de prompts. As consultas mudam com o tipo do evento e com o que ele vai descobrindo |
| **Tenta se derrubar** | Antes de recomendar, faz ao menos uma consulta que poderia provar que ele está errado |
| **Só vê o passado** | As ferramentas ficam presas à linha e ao instante do evento. Nada depois da hora do evento entra na conta |
| **Laço limitado** | No máximo 8 consultas. Passou disso, encerra com a confiança baixa e marca "precisa de atenção" |
| **Saída validada** | Recomendação, confiança, justificativa e texto saem num formato verificado. Resposta malformada vira erro, nunca decisão |
| **Rastro completo** | Cada consulta fica gravada e aparece no painel. O operador vê por que o agente recomendou |
| **Aprende com o operador** | `consultar_decisoes` mostra como o operador decidiu casos parecidos, e o agente mantém o critério |
| **Custo à vista** | Tokens e gasto de cada triagem aparecem no painel, cerca de US$ 0,02 por evento |

### Agente do passageiro: como ele responde

Atende pelo WhatsApp (Cloud API da Meta) e pelo `/chat`. A cada mensagem, ele escolhe entre **11 ferramentas** e faz até **8 passos** antes de responder:

| Ferramenta | Para quê |
| --- | --- |
| `planejar_viagem` | Como ir de A para B: pontos a até 600 m a pé, o ônibus que dá tempo de pegar e a hora de chegada |
| `buscar_pontos` | Ponto pelo nome, pela rua ou pela localização |
| `proximos_onibus` | Quando passam os próximos ônibus num ponto |
| `onibus_da_linha` | Onde estão os ônibus de uma linha |
| `previsao_do_onibus` | A que horas chega quem já está no ônibus |
| `linhas_entre` · `buscar_linhas` | Linhas que ligam dois pontos e linhas de um bairro |
| `gerenciar_assinaturas` | Acompanhar e deixar de acompanhar linhas |
| `pedir_localizacao` | Mostra o botão de mandar localização, só quando a origem não foi dita |
| `mandar_no_mapa` | Marca o embarque e o desembarque no mapa ao vivo da pessoa |
| `responder_em_audio` | Manda a resposta também como nota de voz |

| Proteção | Como funciona |
| --- | --- |
| **Nenhum número inventado** | Todo horário, minuto e número de ônibus vem de uma ferramenta. Sem dado, ele diz que não há dado |
| **O código monta o que é sensível** | O link do mapa e a identidade da pessoa nunca são escolhidos pelo modelo. O link usa um token aleatório, sem o telefone |
| **Informação não é alerta** | "Quando passa?" ele responde sozinho. "Há um problema na linha" só chega depois de uma pessoa aprovar |
| **Sabe dos avisos que mandou** | Quando a pessoa pergunta depois de um aviso, ele responde já sabendo do aviso |
| **Tetos de uso** | Limite de respostas por conversa por hora, para o serviço público não esvaziar os créditos |

### Onde está a revisão humana

| Passo | Quem faz |
| --- | --- |
| Responder "quando passa" e "como chego" | Agente do passageiro, sozinho, com dados das ferramentas |
| Detectar o evento | Código (regras) |
| Investigar e recomendar | Agente investigador |
| Aceitar, ajustar ou rejeitar | **Operador humano** |
| Entregar o aviso a quem acompanha a linha | Código, só depois da decisão |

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

**Para testar a voz**, escreva `me responde em áudio: quando passa o 371 no Maracanã?`. A resposta vem em texto e com um tocador de áudio na própria conversa.

É o mesmo agente que atende no WhatsApp. O número do WhatsApp é de teste da Meta e só entrega para telefones cadastrados, por isso o `/chat` é o caminho para quem está de fora. No WhatsApp, a nota de voz enviada pela pessoa é transcrita e respondida do mesmo jeito.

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

### 5. No padrão dos aplicativos de mobilidade (GTFS-realtime)

A Prefeitura já publica a posição dos ônibus em GTFS-realtime, mas não publica a chegada prevista nem os avisos da operação. O Busão AÍ publica os três componentes que o Desafio Rio pede, no formato que Google Maps, Moovit e outros aplicativos já sabem ler:

| Feed | Rota | O que traz |
| --- | --- | --- |
| Trip Updates | [/gtfs-rt/trip-updates](https://busaoai.digitalnvm.com/gtfs-rt/trip-updates?formato=json) | A chegada prevista nos próximos 15 pontos de cada ônibus localizado num traçado. É a mesma previsão da API e dos CSVs |
| Vehicle Positions | [/gtfs-rt/vehicle-positions](https://busaoai.digitalnvm.com/gtfs-rt/vehicle-positions?formato=json) | O último GPS de cada ônibus, com linha, sentido e próximo ponto |
| Service Alerts | [/gtfs-rt/alerts](https://busaoai.digitalnvm.com/gtfs-rt/alerts?formato=json) | Só os avisos que um operador aprovou, por uma hora a partir da decisão |

Sem parâmetros, o feed sai em Protocol Buffers, como manda a especificação. Com `?formato=json`, sai o mesmo conteúdo para ler no navegador. Como nas outras rotas, `em` escolhe o instante; sem ele, vale o relógio do serviço. Posições e chegadas andam em passos de 30 s e são montadas uma vez por passo (cerca de 1,3 s para a frota inteira de um sábado, 1.700 ônibus com previsão).

```bash
curl -s https://busaoai.digitalnvm.com/gtfs-rt/trip-updates -o trip-updates.pb
```

## O desafio, nível por nível

| Nível | Meta da Prefeitura | O que entregamos | Resultado |
| --- | --- | --- | --- |
| **1. Previsão de chegada** | Erro de até 2 min em 90% dos casos | Previsão por trecho, no deploy e em CSV | **77,4%** dentro de 2 min, num dia que o modelo nunca viu. A linha de base da organização faz 41,4% |
| **2. Detector de eventos** | Alerta em até 2 min, com evidência | Regras para comboio, buraco, desvio e atraso | 861 eventos nos dois sábados, cada um com evidência e confiança |
| **3. Agente de triagem** | Outro modelo avalia, um operador decide | Agente investigador, fila do operador e registro das decisões | 10 eventos reais triados: 7 "avisar" e 3 "não avisar", com 4 ou 5 consultas cada |
| **Bônus. Feed GTFS-realtime** | Trip Updates, Vehicle Positions e Service Alerts | Os três componentes em `/gtfs-rt/`, a cada 30 s | Chegada prevista em 12,9 pontos à frente, em média, para cada ônibus localizado; só avisos aprovados viram alerta |

Método, números e limites da previsão em [second-brain/validacao.md](second-brain/validacao.md).

Arquivos de entrega:

- [entregas/previsoes-caso-principal.csv](entregas/previsoes-caso-principal.csv): 42.480 pedidos, nenhum em branco
- [entregas/previsoes-caso-adicional.csv](entregas/previsoes-caso-adicional.csv): 226 pedidos
- [entregas/eventos.csv](entregas/eventos.csv): 861 eventos
- `decisoes.csv`: gerado ao vivo em [/v1/decisoes.csv](https://busaoai.digitalnvm.com/v1/decisoes.csv), com as decisões que o operador registra no painel

## Como a previsão é feita

1. Os pontos pedidos são localizados num traçado da linha, na ordem do trajeto.
2. O último GPS do veículo é projetado nesse traçado, para saber quanto do trecho atual falta.
3. A chegada soma o tempo típico de cada trecho à frente: a mediana do que os ônibus levaram naquele trecho em três sábados do histórico.
4. Trecho sem histórico usa o tempo planejado do GTFS, corrigido. Sem nada, vale 1,3 minuto por ponto. Nenhum pedido fica em branco.

Só entra na conta o GPS medido antes do instante da previsão e recebido em um minuto anterior a ele, como manda o desafio. O modelo aprende por linha e por trecho, nunca por veículo.

Escolhemos código em vez de aprendizado de máquina de propósito: cada previsão diz de onde veio (`trechos`, `planejado` ou `regra`), roda em milissegundos e pode ser conferida à mão. É ela que os dois agentes consultam.

## Arquitetura: o serviço por dentro

Um serviço Python só, em Docker, com os dados em Parquet lidos pelo DuckDB e o estado (triagens, decisões, assinaturas e avisos) em SQLite.

| Pasta | Papel |
| --- | --- |
| `preparo/` | Transforma os dados brutos nas tabelas: roteiro, tempos por trecho e GPS do replay |
| `nucleo/` | A previsão, as passagens e o detector. Uma função só atende o CSV e a API |
| `agente/` | Agente investigador: ferramentas, laço e registro das decisões |
| `api/` | Rotas HTTP (FastAPI), agente do passageiro, voz (`voz.py`), WhatsApp, páginas e servidor MCP |
| `scripts/` | Geração das entregas e validação |
| `data/modelo/`, `data/replay/` | Tabelas Parquet que o serviço lê |
| `tests/` | Testes automáticos |
| `deploy/` | Serviço, proxy e script de publicação |
| `second-brain/` | Planejamento e decisões do time |

### Engenharia

- **A API e os CSVs usam a mesma função.** Um teste passa os 42.706 pedidos oficiais pela API e compara com os arquivos entregues, linha a linha.
- **Validado contra a organização.** Nosso medidor dá o mesmo resultado que o `avaliar_previsao.py` deles, e as passagens calculadas reproduzem 99,2% das chegadas observadas.
- **Voz sem chave de API.** A transcrição roda no próprio servidor, e a fala usa as vozes neurais públicas do edge-tts.
- **Deploy automático.** Um push na branch `production` roda os testes no GitHub Actions e, se passarem, atualiza o servidor. Ver [.github/workflows/deploy.yml](.github/workflows/deploy.yml).
- **Ao vivo com uma chave (beta).** O painel do operador tem a chave **Replay | Ao vivo**, que vale para o serviço inteiro (painel, WhatsApp, MCP e API). O padrão é o replay. Ao vivo, o GPS vem do GTFS-Realtime da Prefeitura, que um coletor consulta a cada 30 s, e o relógio é o de verdade. A previsão, o detector e os agentes não mudam.
  - O feed não traz linha nem traçado: os dois saem do `route_id`, do `direction_id` e do `trip_id`, que batem com o GTFS do roteiro. Cerca de 99% dos ônibus ficam localizados.
  - A troca exige o token do operador e fica gravada.
  - Se o feed cair, o serviço fica sem ônibus e o painel avisa. Ele não volta sozinho ao replay.
  - Pedidos com `em` de mais de 2 horas atrás continuam no replay, então a API do desafio responde igual com a chave em qualquer posição.
- **Cuidados de deploy público.** Teto de triagens e de conversas por hora, decisão do operador protegida por token, telefone mascarado nas rotas e nos registros.

### Rotas principais

| Rota | Para quê |
| --- | --- |
| `POST /v1/agente/conversa` | Conversa com o agente do passageiro, sem WhatsApp |
| `/webhooks/whatsapp` | Mensagens e notas de voz do WhatsApp |
| `GET /v1/minhas-linhas/{token}` | Linhas acompanhadas, avisos e relógio da pessoa |
| `POST /v1/triagens` | Roda o agente investigador num evento |
| `POST /v1/triagens/{id}/decisao` | O operador aceita, rejeita ou ajusta |
| `GET /v1/decisoes.csv` | Decisões no formato de entrega |
| `POST /v1/previsoes` | Quando um veículo chega a cada ponto de uma lista |
| `POST /v1/previsoes/lote` | Recebe o CSV de pedidos e devolve o CSV de entrega |
| `GET /v1/pontos/{stop_id}/previsoes?em=` | Próximos ônibus a chegar num ponto |
| `GET /v1/eventos?servico=371&em=` | Eventos candidatos de uma linha |
| `GET /v1/saude` | Estado do serviço e janelas de dados |
| `GET /v1/fonte`, `POST /v1/fonte` | A chave replay ou ao vivo (beta) e a saúde do feed; trocar exige o token do operador |
| `GET /gtfs-rt/trip-updates` | Feed GTFS-realtime com a chegada prevista nos próximos pontos |
| `GET /gtfs-rt/vehicle-positions` | Feed GTFS-realtime com a posição de cada ônibus |
| `GET /gtfs-rt/alerts` | Feed GTFS-realtime com os avisos aprovados pelo operador |

## Limites que conhecemos

- **Previsão abaixo da meta.** 77,4% contra os 90% da Prefeitura.
- **Ao vivo ainda é beta e acerta menos que o replay.** Com o GTFS-Realtime da Prefeitura (sábado, 17h14), a previsão acertou 68,5% dentro de 2 minutos, em 16.314 pedidos de 296 linhas, contra 33,8% da regra de bolso. Metade dos trechos rodados ao vivo não tem tempo aprendido no histórico e usa o planejado do GTFS. Detalhes em [second-brain/validacao.md](second-brain/validacao.md). A API centralizada de frota da SMTR estava fora do ar, por isso o ao vivo usa o GTFS-Realtime.
- **"Viagem que não saiu" não é detectada.** Os outros quatro tipos são.
- **Evento é candidato, não fato.** Os dados não trazem cancelamento nem desvio confirmado; por isso a decisão é de uma pessoa.
- **Só rota direta.** O agente do passageiro ainda não planeja baldeação.
- **A transcrição pode errar.** Números e nomes de ponto ditos em voz são os mais difíceis; o agente confirma quando fica ambíguo.
- **Tarifa de referência.** O total da viagem no mapa usa um valor configurável, que não vem dos dados da SMTR.
- **WhatsApp com número de teste.** Só entrega para telefones cadastrados no painel da Meta.
- **Feed GTFS-realtime sem trip_id no replay.** Os arquivos do replay não trazem a viagem; ao vivo, o `trip_id` é o que o feed da Prefeitura informou, repassado como veio. Sem ele, a viagem é identificada por linha, sentido e veículo, e um aplicativo que exige o `trip_id` do GTFS estático pode ignorar a entrada.

## O que veio pronto

- **Dados:** GPS, GTFS, chegadas observadas e pedidos fornecidos pela organização, com origem na SMTR, Prefeitura do Rio de Janeiro. Não estão no repositório, exceto as tabelas derivadas em `data/`.
- **Medição:** a nota segue o `avaliar_previsao.py` da organização, usado para conferência.
- **Bibliotecas:** FastAPI, Uvicorn, DuckDB, NumPy, o SDK da Anthropic e o SDK de MCP. Na voz, faster-whisper (com o modelo Whisper), PyAV e edge-tts. No mapa, Leaflet e OpenStreetMap. Para testes, pytest e httpx.
- **Identidade visual:** paleta do manual de marca da Prefeitura do Rio.

A versão entregue no hackathon foi escrita no dia 28/11/2026, depois das 10h. O que veio depois, como a licença, o feed GTFS-realtime e o guia de contribuição, está no histórico de commits.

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

Os agentes precisam de `ANTHROPIC_API_KEY`. Na primeira nota de voz, o modelo Whisper (`small`, cerca de 480 MB) é baixado para o cache. As demais variáveis estão em [.env.example](.env.example).

## Vídeo demo

- [Demo de 60 segundos](https://drive.google.com/file/d/1Y0SYVJATIEdwwKfatntSaqFQpI2wt0_d/view?usp=sharing)
- Vídeo completo 6 minutos https://drive.google.com/file/d/1gZv6-5PyOUc_KeMsiIwLu2GnLGVbZJ6x/view?usp=sharing

## Contribuir e licença

O Busão AÍ é código aberto, sob a [licença MIT](LICENSE): qualquer prefeitura, empresa ou pessoa pode usar, adaptar e publicar. Para rodar, testar e mandar uma mudança, veja o [guia de contribuição](CONTRIBUTING.md). Os testes rodam sozinhos em todo pull request.

---

Fonte dos dados: SMTR, Prefeitura do Rio de Janeiro.
