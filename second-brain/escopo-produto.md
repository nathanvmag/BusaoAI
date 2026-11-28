# BUSÃO — escopo da ideia

Escopo do produto, como o time escreveu (versão 7 das notas). Não é plano de construção: o que entra hoje e em que ordem está em [plano-fases.md](plano-fases.md).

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
| Categorizar evento | Evento | Dados estruturados do evento, nível de impacto, motivo, e com que frequência acontece nesse dia da semana e horário |
| Buscar eventos nas vias | Região | Acidentes e outros eventos de trânsito (a ideia original era o Waze) |
| Relacionar eventos | Eventos próximos | Uma visão de um possível problema maior |

- Relacionar eventos entre si: "parece ser um problema maior", "parece ser engarrafamento".
- Ter um agente para categorizar os eventos.
- Usar uma API de feriados para saber se é feriado ou se há feriado logo antes ou depois ("amanhã é feriado, deve ter muita gente indo para a Região dos Lagos").
- Tipos diferentes de alerta, conforme o evento e o nível de impacto.
- Dashboard para o operador ver tudo e decidir se manda ou não cada alerta.

## Trajeto

- Passar por um ponto intermediário escolhido ou excluir um bairro do caminho.
- Sugerir rotas alternativas com base no evento e na hora em que a pessoa precisa chegar.
- Incluir o metrô quando possível, usando a API de estações do DATA.RIO.
- Dizer o preço de cada modal e o total, com as integrações (Jaé, Riocard): ônibus com metrô, metrô com BRT etc.
- Salvar uma rota de rotina, como o caminho de casa para o trabalho.
- Avisar a hora de sair de casa para o ponto, com base na localização da pessoa. Idosos não podem ficar muito tempo em pé, e isso também evita pontos lotados.
- Avisar quando descer, depois que a pessoa já está no ônibus (pelo WhatsApp ou pelo app).

## Acessibilidade e segurança

- Transcrever o áudio dos usuários e responder em áudio curto e claro, fácil de entender para quem tem baixa audição.
- Modo só áudio, para usar no fone sem pegar o celular na rua.
- Modo PCD: compartilhar o trajeto com uma pessoa de confiança, que também recebe as atualizações em tempo real.
- Conversar em outras línguas, pensando em estrangeiros.
- Canal de denúncia quando o ônibus passa direto pelo passageiro.
- Canal de denúncia de assédio, onde mulheres podem denunciar e saber de casos. Talvez saber quantas mulheres estão no ônibus, informação restrita a mulheres.
- Integração com o app Fogo Cruzado.

## Turismo e cidade

- Destinos turísticos a um clique (museus, Pão de Açúcar, Cristo, Forte de Copacabana), com informações de entrada e dias de gratuidade.
- Área de pontos úteis da cidade: Prefeitura, delegacias, Detran.

## Colaboração

- O usuário informa se há trânsito onde está, como no Google Maps, Moovit ou Waze, para ajudar outros usuários.

## App web

- Mapa com a localização do usuário e a posição de cada ônibus que ele escolheu acompanhar.
- Mostrar quando foi a última atualização da posição de cada ônibus ("há 8 minutos", "agora mesmo").
- O usuário pode mudar as linhas que acompanha.
- Se mudar no app, o WhatsApp já sabe e passa a informar eventos das novas linhas.
- Pesquisa de linhas por critérios diferentes.

## Extra

- Abrir um MCP para LLMs se conectarem ao programa.

## Design

- Cores cariocas, mas sem breguice.
- Lema forte e atemporal.
