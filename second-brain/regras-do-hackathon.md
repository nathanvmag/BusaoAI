# Regras do hackathon

Resumo do que vale para o time. A fonte é o repositório da organização: <https://github.com/jucmaluco/builders-day-rio>. Em caso de dúvida, vale o texto de lá.

## Prazos

| Horário | O que acontece |
| --- | --- |
| **17h30** | Prazo final de entrega pelo formulário: link do repositório público e do deploy |
| 18h30 | Os cinco finalistas apresentam, 6 minutos cada, com corte seco |
| 19h30 | Premiação |

Entregas progressivas são aceitas. Vale a mais recente até o prazo.

## Obrigatório

- Repositório público no GitHub, com primeiro commit depois das 10h de 28/11.
- Deploy funcionando, que uma pessoa de fora consiga testar sozinha no próprio computador.
- A previsão de chegada disponível no deploy.
- README com: nome do time, integrantes, trilha, problema, resumo, arquitetura, o que veio pronto, link do deploy com exemplo de teste.

Opcional, mas pesa: `previsoes-caso-principal.csv` (42.480 pedidos), `previsoes-caso-adicional.csv` (226 pedidos), `eventos.csv` (Nível 2), `decisoes.csv` (Nível 3) e vídeo de até 60 segundos. O README da trilha marca os quatro CSVs como opcionais.

## Desclassifica

- Deploy que roda só em `localhost` ou que não funciona.
- Resultado fixo no código apresentado como se fosse ao vivo.
- Evidência de desenvolvimento anterior às 10h.
- Tentar descobrir as datas reais dos casos ou buscar as chegadas na API.

## Critérios

| Critério | Peso | Pergunta central |
| --- | --- | --- |
| Impacto Real | 30 | O usuário usaria isso hoje para gerar impacto real? |
| Fluxo Agêntico | 20 | Os agentes fazem o trabalho de verdade, com ferramentas, decisão e revisão humana? |
| Produto | 15 | O usuário consegue concluir a tarefa e entender o resultado? |
| Engenharia | 15 | Qual a qualidade técnica e a escalabilidade para produção? |
| Ideia | 10 | Quão inovadora e eficaz é a ideia? |
| Apresentação | 10 | Quão bem o protótipo e a história foram apresentados? |

Cada critério vale de 1 a 5. O empate é decidido por Impacto Real. O usuário desta trilha é o cidadão e o servidor que opera o serviço.

## O desafio, em três níveis

| Nível | O que construir | Meta da Prefeitura |
| --- | --- | --- |
| 1. Previsão de chegada | O instante em que o veículo chega ao ponto | Erro de até 2 min em 90% dos casos |
| 2. Detector de eventos | Atraso, viagem que não saiu, desvio, comboio e buraco, com evidência | Alerta em até 2 min |
| 3. Agente de triagem | Outro modelo avalia o alerta; um operador aceita, rejeita ou ajusta | 85% de concordância entre IA e operador |

Bônus: publicar o resultado como feed GTFS-realtime.

## Como a nota de previsão é calculada

1. Cada pedido pergunta quando um veículo chega a um dos próximos 15 pontos.
2. Só contam os pedidos em que o veículo chegou em até 20 minutos. O time não sabe quais são.
3. Pedido sem previsão conta como erro.
4. A nota é a parcela desses pedidos com erro de até 2 minutos.

Referências no caso principal: a linha de base faz 41,4% e a regra de 1,3 minuto por ponto faz 46,0%.

## Regra de corte dos dados

Para uma previsão feita em `feita_em`, só vale o registro de GPS que atende às duas condições:

- `datetime` anterior a `feita_em`;
- `minuto_utc` anterior a `feita_em`.

O histórico de outros dias pode ser usado à vontade.

## Cuidados com os dados

- Os códigos de veículo dos casos foram trocados. Aprender por linha, trecho e horário, nunca por veículo.
- Evento é candidato, não fato: os dados não trazem cancelamento nem desvio confirmado.
- O detector e a triagem não podem ser o mesmo modelo.
- Citar a fonte como "SMTR, Prefeitura do Rio de Janeiro".
