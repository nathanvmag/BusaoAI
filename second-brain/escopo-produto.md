# BUSÃO — escopo da ideia

Escopo inicial do produto, como o time escreveu. Ainda não é plano de construção.

## Ideias

- WhatsApp como ponto de entrada principal: democrático e universal.
- Aplicação web com mapa e a localização do usuário.

## Chatbot do WhatsApp

- O usuário entra na conversa e manda um "Oi" ou qualquer mensagem.
- O chatbot responde com uma mensagem introdutória, explicando o que faz e o que o usuário pode pedir.
- O usuário pode fazer diferentes ações por mensagem:
  - Falar para onde quer ir e perguntar como chegar lá.
    - Pode ser do lugar onde está ou de outro lugar.
    - "Quero ir de Copacabana para Campo Grande. Como eu vou?"
    - "Quero ir pra Olegário Maciel 122" (checa a localização).
  - Pedir para acompanhar uma ou mais linhas.
  - Pedir para parar de acompanhar uma ou mais linhas.
  - Pedir atualizações das linhas que acompanha, ou de outras.
  - Fazer perguntas sobre o status de alguma linha.
  - Fazer perguntas sobre o trajeto depois que subir no ônibus (ou antes).
    - "Que horas devo chegar lá?"
    - "Vou pegar muito trânsito?"
  - Pedir trajetos futuros, respondidos com base no mesmo trajeto, no mesmo dia da semana e horário, no passado.
- Responde às perguntas da pessoa numa conversa natural.
- Sugere linhas com base em onde a pessoa está e para onde quer ir (estilo Google Maps).
- A pessoa pode escolher acompanhar uma ou mais linhas.
- O chatbot avisa periodicamente onde está cada ônibus acompanhado (períodos fixos, a definir).
- O chatbot avisa quando eventos acontecem (atraso incluso).
- No WhatsApp, ele pede a localização e o usuário só precisa clicar em "Sim".

## Agentes e ações

Os agentes têm as diferentes ações e ativam outros agentes.

| Ação | Entrada | Saída |
| --- | --- | --- |
| Propor trajeto | Origem, destino, horário (tempo real ou futuro) | Opções de trajeto, com tempo total e hora de chegada |
| Checar status de linhas | Número da(s) linha(s) | Status atual da(s) linha(s) |
| Adicionar ou remover linhas acompanhadas | Número da(s) linha(s) | Nova lista de linhas |
| Categorizar evento | Evento | Dados estruturados do evento, nível de impacto, motivo, e se é comum ou raro |

- Relacionar eventos entre si: "parece ser um problema maior", "parece ser engarrafamento".
- Ter um agente para categorizar os eventos.

## App web

- Mapa com a localização do usuário e a posição de cada ônibus que ele escolheu acompanhar.
- O usuário pode mudar as linhas que acompanha.
- Se mudar no app, o WhatsApp já sabe e passa a informar eventos das novas linhas.
- Pesquisa de linhas por critérios diferentes.

## Extra

- Abrir um MCP para LLMs se conectarem ao programa.
