# O plano da API atende ao produto?

Comparação entre o escopo do BUSÃO ([escopo-produto.md](escopo-produto.md)) e o plano da API ([api-e-dados.md](api-e-dados.md)). Não planeja o produto: só verifica se a base serve.

## Resposta curta

A base serve e nada precisa ser jogado fora. A previsão de chegada é o alicerce de quase tudo que o produto promete. Faltam **quatro blocos** na API, e há **um desencontro com as regras do hackathon** que precisa de decisão.

## Capacidade por capacidade

| O produto quer | A API de hoje | Situação |
| --- | --- | --- |
| Status de uma linha | `veiculos`, `passagens`, `eventos` | **Quase.** Falta uma rota que junte os três: `GET /v1/linhas/{servico}/status` |
| "Que horas devo chegar lá?" (já no ônibus) | `previsoes` | **Atende.** É a previsão do veículo para o ponto de destino |
| "Vou pegar muito trânsito?" | `tempos_trecho` + `posicoes` | **Quase.** Falta expor o ritmo atual contra o típico: `GET /v1/tracados/{shape_id}/ritmo` |
| Onde está cada ônibus acompanhado (mapa e aviso periódico) | `veiculos` | **Atende** |
| Avisar quando acontece um evento | `eventos` + triagem | **Atende**, mas falta quem dispara o aviso (ver "Assinaturas") |
| Categorizar evento: impacto, motivo, comum ou raro | Agente de triagem | **Quase.** Impacto e motivo cabem na saída do agente. "Comum ou raro" exige rodar o detector no histórico |
| Relacionar eventos ("parece engarrafamento") | Nada | **Falta** uma ferramenta: `consultar_eventos_proximos` |
| Propor trajeto de A até B | Nada | **Falta o bloco inteiro** (ver "Trajeto") |
| Linhas perto de mim | Nada | **Falta:** `GET /v1/pontos/proximos?lat=&lon=` |
| Acompanhar e deixar de acompanhar linhas | Nada | **Falta o bloco inteiro** (ver "Assinaturas") |
| Trajeto futuro, por dia da semana e horário | `tempos_trecho` | **Limitado** pelo histórico disponível (ver abaixo) |
| MCP para outros LLMs | Ferramentas do agente | **Encaixa.** As mesmas funções viram ferramentas MCP |

## Os quatro blocos que faltam

### 1. Trajeto

Precisa de três coisas que a API não tem: transformar endereço em coordenada, achar os pontos próximos da origem e do destino, e achar linhas que ligam os dois. A versão simples, sem baldeação, sai de uma consulta em `tracado_pontos`: traçados que passam por um ponto perto da origem e, depois, por um ponto perto do destino. Baldeação é outro tamanho de problema.

Endereço em coordenada depende de um serviço externo de geocodificação. No WhatsApp, a localização que o usuário compartilha já vem em coordenada.

### 2. Assinaturas

O produto guarda estado por usuário: quais linhas cada telefone acompanha. A API de dados não tem usuário. São rotas novas e uma tabela nova (`usuario`, `servico`), que precisa de um banco que aceite escrita.

### 3. Disparo de avisos

Avisar periodicamente e avisar em evento exige um processo rodando em segundo plano, que olha as assinaturas e envia mensagens. A API só responde quando perguntam.

### 4. Tempo real

Ver a seção seguinte.

## Tempo real: como a API dos ônibus entra

O desenho já prevê isso, por causa do parâmetro `em`.

- **Replay:** `em` é um instante do passado e os dados vêm dos arquivos.
- **Ao vivo:** `em` é agora e os dados vêm de um coletor que consulta a API da SMTR uma vez por minuto e grava na mesma tabela `posicoes`.

O resto do código não muda: limpeza, projeção, previsão e detector são os mesmos.

O que saber sobre a API da SMTR:

- Devolve um minuto por consulta, em páginas de até 5.000 registros.
- Aceita até 5 requisições por segundo.
- O dado chega com atraso: nos arquivos, a maioria dos registros chega em menos de um minuto, mas houve atraso de 8 minutos.
- O BRT aparece ao vivo, mas não está no histórico. O modelo não aprendeu trechos de BRT.

Limite honesto: o histórico entregue cobre **três sábados, das 10h às 11h30**. Os tempos por trecho foram aprendidos nessa janela. Ao vivo, fora dela, a previsão depende do ajuste pelo ritmo atual do ônibus. Para "trajeto futuro por dia e horário" seria preciso mais histórico, que fica no BigQuery da Prefeitura (`rj-smtr`, conjunto `monitoramento`).

## O desencontro com as regras

O produto é todo voltado ao passageiro. O Nível 3 do desafio pede **um operador humano** que aceita, rejeita ou ajusta cada alerta, com a decisão registrada. A rubrica de Fluxo Agêntico (20 pontos) dá nota 4 e 5 só quando há revisão humana encaixada.

No escopo do BUSÃO, o agente "Categorizar evento" decide sozinho e o chatbot avisa. Não há operador.

Não é preciso mudar o produto, mas é preciso decidir onde o humano entra. A saída mais barata: manter uma fila de aprovação mínima antes de o aviso sair para os assinantes, com uma pessoa do time como operador. Isso gera o `decisoes.csv`.

## Um risco de entrega

A regra 6 exige que uma pessoa de fora teste o fluxo principal **no próprio computador, sem ajuda do time**. Um produto que só funciona pelo WhatsApp depende de número habilitado e de o jurado entrar na conversa. O caminho de teste dos jurados precisa existir pela web.

## Python e deploy

O serviço de dados continua sendo um só, em Python. O que assusta no deploy se resolve subindo um "hello" hoje cedo, antes de ter modelo: um serviço FastAPI com um Dockerfile, ligado ao repositório, publica a cada push.

O WhatsApp e a tela web podem ser feitos em qualquer linguagem: eles só chamam a API por HTTP. A alternativa de reescrever a previsão em outra linguagem criaria duas implementações, e a API deixaria de bater com os CSVs.

## O que não muda

As entregas obrigatórias continuam as mesmas e vêm antes de qualquer item do produto: os dois CSVs de previsão, o deploy testável e o README.
