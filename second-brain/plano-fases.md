# Plano por fases

Plano de construção do BUSÃO para o resto do dia, montado só com as APIs que o time **já testou e funcionam**. O que não deu para usar hoje está em "Planos futuros".

Prazo: **17h30** no formulário. Às 17h o código para.

## O que é obrigatório

Conferido no README da trilha. Os CSVs são **opcionais**, ao contrário do que diz [regras-do-hackathon.md](regras-do-hackathon.md).

- Repositório público com o primeiro commit depois das 10h.
- Deploy que uma pessoa de fora consiga testar sozinha, sem localhost. A previsão de chegada precisa estar disponível nele. O jurado pode testar pelo celular.
- README com: nome do time, integrantes, trilha, problema, resumo, arquitetura, o que veio pronto, link do deploy e um exemplo de teste.
- Nada de resultado fixo apresentado como ao vivo. Quando usar replay, mostrar o relógio simulado na tela.

## APIs testadas em 28/11

| API | Situação | Para que serve no BUSÃO |
| --- | --- | --- |
| GPS da SMTR (`its.mobilidade.rio/v1/geolocalizacao/veiculos`) | ✅ Funciona sem chave, com dados do minuto atual | Ônibus ao vivo: base da previsão, dos eventos e do mapa |
| GTFS-RT, posições dos veículos (`dados.mobilidade.rio/.../vehicle-positions`) | ✅ Funciona sem chave | Alternativa ao GPS em formato padrão |
| GTFS planejado e arquivos da organização | ✅ Já baixados | Traçados, pontos, histórico e casos da nota |
| Estações do metrô (ArcGIS da Prefeitura, `Transporte_publico/MapServer/19`) | ✅ 41 estações, com integrações e acessibilidade. Licença CC-BY 4.0 | Estação mais próxima e integração com o ônibus |
| BrasilAPI, feriados | ✅ Só os feriados nacionais | Contexto para o agente. Os feriados do Rio entram numa lista fixa |
| Open-Meteo, chuva | ✅ Sem cadastro | Contexto de chuva para o agente |
| TomTom Traffic Incidents (`/traffic/services/5/incidentDetails`) | ✅ Chave no `.env`. Por volta das 13h, devolveu 363 incidentes no Rio: 282 congestionamentos com atraso em segundos e nome das ruas, 77 vias fechadas e 4 obras | Evidência para o agente de triagem: "trânsito parado na Av. Feliciano Sodré, atraso de 16 min" |
| TomTom Traffic Flow (`/traffic/services/4/flowSegmentData`) | ✅ Velocidade atual contra velocidade livre num ponto (no Centro: 19 contra 33 km/h) | Responde "vou pegar muito trânsito?" |
| TomTom Geocoding | ⚠️ Funciona, mas "Olegário Maciel 122" voltou como São Gonçalo e Nova Iguaçu, nunca a Barra | Endereço digitado não é confiável. No WhatsApp, usar a localização compartilhada |

Detalhes da TomTom:
- No parâmetro `language`, `pt-BR` dá erro. Usar `pt-PT`.
- A caixa `-43.80,-23.08,-43.10,-22.75` cobre o município numa chamada só, que devolve cerca de 340 KB.
- O plano grátis tem cota diária. Consultar a cidade inteira a cada 5 minutos, guardando a resposta em cache, dá menos de 300 chamadas por dia.
- Na hora do teste, não havia acidente na lista, só congestionamento, via fechada e obra. O agente não pode contar com acidente sempre.
- Algumas vias fechadas estão abertas há meses. Um bloqueio antigo não explica um atraso de hoje, então o agente compara `startTime` com a hora do evento.

Hoje é sábado. O histórico também é de sábados, das 10h às 11h30. Por isso o modelo aprendido no histórico vale razoavelmente para os dados ao vivo de hoje à tarde. Não vale para outros dias da semana.

## Fase 0: fundação (até ~13h30)

Só o que destrava o resto. Cada item é pequeno.

| Item | Pronto quando |
| --- | --- |
| FastAPI com `/v1/saude`, Dockerfile e deploy | O link abre no celular de alguém do time |
| WhatsApp pelo sandbox da Twilio respondendo "oi" | Um celular de fora entra com "join <código>" e recebe resposta |
| Chave do Claude no `.env`. Chaves do Claude e da TomTom no painel do deploy | Uma chamada de teste do Claude funciona. A da TomTom já foi testada |
| Esqueleto do README | Campos obrigatórios criados, mesmo vazios |
| Nome, lema e 2 ou 3 cores | Decidido uma vez, ninguém volta nisso |

O WhatsApp e a API do Claude ainda não foram testados. São a fundação do produto e precisam ser testados aqui, antes de qualquer outra coisa.

## Fase 1: obrigatório e passageiro (até ~15h)

Ao fim desta fase, o projeto já está classificado e o jurado consegue usar.

| Item | Detalhe |
| --- | --- |
| Tabelas do GTFS | `tracado_pontos` e `tracado_vertices`, como em [api-e-dados.md](api-e-dados.md) |
| Coletor ao vivo | Consulta a API da SMTR a cada minuto e grava em `posicoes`. Os arquivos continuam valendo para replay e medição |
| `prever()` | Primeiro a regra de 1,3 min por ponto. Depois os tempos por trecho, se der tempo de medir |
| Rota `/v1/previsoes` | Sempre com o parâmetro `em` |
| Agente do passageiro (WhatsApp e web) | Ferramentas: próximos ônibus num ponto, status de uma linha, acompanhar e deixar de acompanhar linhas, localização compartilhada no WhatsApp |
| "Há X minutos" | A idade do último GPS aparece em toda resposta sobre um ônibus |
| Linha e ponto favoritos | A "rota de rotina" na versão simples: a pessoa salva o par de linha e ponto que usa todo dia. É uma linha a mais na tabela de assinaturas |
| Entrega | Deploy no ar, README com o exemplo de teste e primeira entrega no formulário |
| CSVs de previsão | Opcionais. Saem da mesma `prever()` com um comando. Gerar se sobrar meia hora |

## Fase 2: eventos, triagem e operador (até ~16h45)

É a fase que vale os 20 pontos de Fluxo Agêntico e boa parte do Impacto.

| Item | Detalhe |
| --- | --- |
| Detector por regras | Buraco de intervalo e comboio primeiro, depois atraso. Roda sobre o GPS ao vivo |
| Agente investigador | Triagem de eventos e de denúncias, como em [agente.md](agente.md), com três ferramentas de contexto novas: `consultar_chuva` (Open-Meteo), `consultar_feriado` (BrasilAPI e lista do Rio) e `consultar_incidentes` (TomTom, incidentes num raio do ônibus parado) |
| "Vou pegar muito trânsito?" | Ferramenta `consultar_transito` do agente do passageiro: velocidade atual contra velocidade livre (TomTom Flow) em pontos do trajeto que falta |
| Tela do operador | Aceita, rejeita ou ajusta cada alerta. A decisão fica gravada e gera o `decisoes.csv` |
| Aviso aos assinantes | Alerta aprovado vai pelo WhatsApp para quem acompanha a linha |
| Linha alternativa | Junto do aviso: outras linhas que passam no mesmo ponto e quando chegam |
| "Hora de sair de casa" | A pessoa compartilha a localização e diz a linha e o ponto. O agente calcula a caminhada até o ponto a cerca de 0,8 m/s, um ritmo pensado em idosos, e cruza com a previsão de chegada. Quando chega a hora, avisa "saia agora" pelo WhatsApp. Usa `prever()` e a posição do ponto em `tracado_pontos`. Nenhuma API nova |
| Denúncia de "ônibus passou direto" | A pessoa informa a linha, o ponto e o horário. O agente confere no GPS, com `consultar_passagens` e `consultar_trajeto`, se algum veículo passou pelo ponto sem parar. A denúncia vai para a tela do operador com essa evidência. É mais um fluxo agêntico com decisão humana, usando as mesmas ferramentas da triagem |

Cuidado: feriados, chuva e incidentes são de **hoje**. Só podem ser cruzados com os dados ao vivo. Nunca com os acervos, que têm as datas trocadas.

Cuidado: "passou direto" é **candidato, não fato**. O GPS manda um registro a cada 10 a 27 s e pode esconder uma parada curta. O texto nunca afirma que o motorista errou.

## Fase 3: se sobrar tempo (até 17h)

Só depois que as fases 1 e 2 estiverem estáveis no deploy.

| Item | Por que é barato |
| --- | --- |
| Mapa web com os ônibus acompanhados e a localização do usuário | Leaflet sobre `/v1/veiculos`, que já existe |
| Estação de metrô mais próxima nas respostas | Uma consulta ao ArcGIS, que já foi testada |
| Outras línguas | O modelo responde na língua de quem escreve |
| Servidor MCP | As ferramentas do agente já existem |
| Modo PCD com pessoa de confiança | Um segundo número recebe os mesmos avisos: é uma assinatura com dois destinatários. Limite: essa pessoa também precisa entrar no sandbox da Twilio |

## 17h às 17h30: congelar

- Parar de codar.
- Testar o fluxo do README num celular de fora do time.
- Conferir o README e enviar o formulário.

## Planos futuros

Ficam fora de hoje, mas entram no pitch como próximos passos.

### APIs que não deram para usar hoje

| Fonte | Por que ficou de fora |
| --- | --- |
| HERE Traffic | Descartada. A TomTom cobre o mesmo dado |
| Fogo Cruzado (API) | Exige autorização prévia da equipe deles. Os dados podem ser baixados em CSV pela busca do site |
| Ocorrências do COR (`datario.adm_cor_comando`) | O pipeline que alimenta a tabela não muda desde março de 2024. Precisaria de login no BigQuery para confirmar |
| API do Escritório de Dados (`api.dados.rio`) | Fora do ar (503) |
| Leituras do Alerta Rio | O serviço ArcGIS só traz a localização das estações |
| INMET | Respondeu vazio |
| Alertas de serviço da SMTR (GTFS-RT) | O endereço dá 404 |
| Waze | Não há API pública. Exige parceria pelo Waze for Cities |

### Funcionalidades

- Trajeto de A até B com baldeação, incluindo o metrô com intervalos estimados.
- Rota de rotina completa: o trajeto de A até B salvo. Depende do trajeto com baldeação.
- Rotas alternativas a partir do evento e da hora em que a pessoa precisa chegar.
- Preço por modal e total, com as integrações do Jaé e do Riocard.
- Aviso de "desça no próximo ponto".
- Áudio para acessibilidade: transcrever o que o usuário manda e responder em áudio curto.
- Modo só áudio, para usar no fone sem pegar o celular na rua.
- Evitar bairros no trajeto e integrar com o Fogo Cruzado, que exige autorização prévia para a API.
- Canal de denúncia de assédio, para mulheres.
- Relatos dos usuários sobre trânsito.
- Turismo: destinos a um clique (museus, Pão de Açúcar, Cristo, Forte de Copacabana), com informações de entrada e dias de gratuidade. Precisa de uma lista curada; nenhuma fonte foi testada.
- Pontos úteis da cidade (Prefeitura, delegacias, Detran). Provavelmente existem como camadas no ArcGIS da Prefeitura, mas nenhuma foi testada.
- Previsão por dia da semana e horário, com o histórico completo do BigQuery da Prefeitura (`rj-smtr`, conjunto `monitoramento`).
