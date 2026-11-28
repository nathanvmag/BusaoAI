# Validação da previsão, do detector e da API

A previsão acerta **77,4% dentro de 2 minutos** na rede inteira, num sábado que ficou fora do treino. A linha de base da organização faz 41,4% e a regra de bolso, 46,0%. A API devolve exatamente os mesmos números dos CSVs entregues, nos 42.706 pedidos.

A nota real dos dois casos de entrega não é conhecida: o gabarito fica com os jurados.

## O que foi validado

| # | O quê | Como | Resultado |
| --- | --- | --- | --- |
| 1 | Arquivos baixados | SHA-256 contra `ARQUIVOS.md` da organização | 32 arquivos conferem |
| 2 | Roteiro a partir do GTFS | Contagens e a linha 629 | 961 traçados, 494 linhas; `pttw` com 102 pontos e 30,13 km |
| 3 | Leitura e limpeza do GPS | Testes unitários e o exemplo da 629 | 35 veículos, horários sempre crescentes |
| 4 | Regra de corte | Testes: medido antes de `feita_em` e recebido em minuto anterior | Registro recebido no minuto do pedido não entra |
| 5 | Nossa medição | Mesma entrada no `avaliar_previsao.py` da organização | Mesmo resultado: 967 acertos em 1.158 |
| 6 | Modelo, cinco exemplos | Treino em 07/11 e 14/11, medida em 21/11 | 78,2% |
| 7 | Modelo, rede inteira | Pedidos montados para todos os veículos de 21/11 | 77,4% em 64.184 pedidos de 308 linhas |
| 8 | Formato das entregas | Chaves, ordem, brancos e horários contra os pedidos oficiais | 42.480 e 226 linhas, sem problema |
| 9 | API igual ao CSV | Todos os pedidos oficiais pela rota de lote | 42.706 linhas idênticas |
| 10 | Rota unitária igual ao CSV | Todo o caso adicional e uma amostra do principal | 226 e mais de 3.000 previsões idênticas |
| 11 | Contêiner Docker | Lote do caso adicional pelo serviço no contêiner | Idêntico ao CSV; 143 MB de memória |
| 12 | Passagens por ponto | Contra as chegadas observadas da organização, cinco exemplos | 99,2% reproduzidas, diferença mediana de 0,3 s |
| 13 | Intervalos, comboios e buracos | Contra os guias dos exemplos | Linhas 629, 557 e 867 batem nos pontos de medição conferidos |
| 14 | Formato do `eventos.csv` | Colunas, identificadores únicos, confiança e horários | 861 eventos, sem problema |

São 266 testes automáticos. Os que usam dados da organização são pulados quando `data/bruto` não está na máquina.

## Nota por linha, nos cinco exemplos

Treino sem o dia 21/11. A coluna "Organização" é a linha de base publicada.

| Linha | Pedidos com resposta | Organização | Regra de bolso | Modelo |
| --- | --- | --- | --- | --- |
| 629 | 1.158 | 45,2% | 30,6% | 83,5% |
| 557 | 1.061 | 38,3% | 64,8% | 76,3% |
| 483 | 708 | 26,1% | 39,8% | 63,8% |
| 867 | 806 | 46,9% | 28,2% | 89,5% |
| 863 | 460 | 42,6% | 51,7% | 71,1% |
| Total | 4.193 | | 42,7% | 78,2% |

## Onde o modelo acerta e onde erra

Na rede inteira, por distância no tempo até a chegada real:

| Horizonte | Pedidos | Dentro de 2 min |
| --- | --- | --- |
| Até 5 min | 22.115 | 96,1% |
| De 5 a 10 min | 20.179 | 80,1% |
| De 10 a 20 min | 21.890 | 56,1% |

O erro cresce com o horizonte, e o modelo erra mais por prever cedo: o ônibus demora mais que o típico em 14,9% dos casos e menos em 7,5%.

Por origem da previsão:

| Origem | Pedidos com resposta | Dentro de 2 min |
| --- | --- | --- |
| `trechos` (mediana do histórico) | 58.191 | 79,2% |
| `planejado` (GTFS corrigido) | 5.986 | 60,1% |
| `regra` (1,3 min por ponto) | 7 | 57,1% |

## A validação na rede inteira é confiável?

Os pedidos oficiais só existem para cinco linhas. Para medir nas outras, o script monta pedidos do jeito descrito em `CHEGADAS.md`. A localização do veículo segue o método da organização (acompanha a posição anterior e exige 30 m de margem para o ponto contar como à frente). Nos cinco exemplos, os pedidos montados reproduzem 99,4% dos oficiais; nas linhas 557 e 863, 100%. A nota na rede (77,4%) ficou próxima da nota nos exemplos (78,2%).

## Detector de eventos (Nível 2)

Não existe gabarito de eventos. O que dá para conferir é a base do detector.

- **Passagens.** O detector parte das passagens dos veículos pelos pontos, calculadas do GPS com o método de `CHEGADAS.md`. Nos cinco exemplos elas reproduzem 99,2% das chegadas observadas da organização, com diferença mediana de 0,3 segundo.
- **Intervalos.** Com as definições dos guias (comboio é intervalo abaixo de 2 minutos; buraco é intervalo acima do dobro da mediana), o resumo por ponto de medição bate com os guias:

| Linha e sentido | Ponto de medição | Passagens | Mediana | Comboios | Buracos |
| --- | --- | --- | --- | --- | --- |
| 629, Saens Peña | José Sombra | 15 | 5,4 min | 0 | 0 |
| 557, Copacabana | Praça Serzedelo Corrêa | 17 | 3,2 min | 5 | 6 |
| 867, Barra de Guaratiba | Clínica da Família Agenor de Miranda Araújo Neto | 6 | 10,5 min | 0 | 0 |
| 867, Terminal Campo Grande | Terminal Mato Alto: Norte | 14 | 1,3 min | 8 | 4 |

Nos outros sentidos há diferenças pequenas (uma passagem a mais ou a menos), porque a organização calcula a posição dos pontos projetando-os no traçado, e este projeto usa a distância que vem no GTFS.

O `entregas/eventos.csv` tem 861 eventos dos dois sábados: 276 buracos, 250 atrasos, 199 comboios e 136 desvios. "Viagem que não saiu" não é detectada, porque exigiria confirmar uma ausência.

## O que foi testado e não entrou

| Tentativa | Resultado na rede | Decisão |
| --- | --- | --- |
| Ajustar pelo ritmo recente do próprio ônibus (peso 0,3) | 76,8% | Fora |
| Ajustar pelo ritmo recente do próprio ônibus (peso 0,6) | 72,3% | Fora |
| Multiplicar o tempo dos trechos por 1,04 | 77,2% | Fora |
| Multiplicar o tempo dos trechos por 1,08 | 75,3% | Fora |

O ritmo recente de um ônibus inclui paradas e semáforos, e não prevê o que vem à frente. Os erros também não se concentram em ônibus parados: 91% dos erros são de veículos em movimento.

## Limites conhecidos

- **A meta da Prefeitura é 90%.** A previsão está em 77,4%.
- **Trechos sem histórico.** No caso principal, 39% das previsões usam o tempo planejado do GTFS, que acerta menos. Na validação, esses casos foram 9% dos pedidos com resposta.
- **Horizonte longo.** Acima de 10 minutos a nota cai para 56%.
- **Histórico curto.** Três sábados, das 10h às 11h30. Fora dessa janela o modelo não foi medido.
- **Início de traçado.** Ônibus no ponto inicial acertam 52%: não há como saber quando saem do terminal.

## Validação com dados ao vivo: 68,5% dentro de 2 minutos

**Fonte:** o GTFS-Realtime de ônibus da Prefeitura (`dados.mobilidade.rio/gtfs/realtime/onibus/vehicle-positions`). A API centralizada de frota (`its.mobilidade.rio`) ficou fora do ar em 28/11/2026: na primeira tentativa, por volta das 13h, ela respondeu com erro 500 em 24 de 26 minutos.

**Como foi medido.** O feed foi consultado a cada 30 s, das 16h59 às 17h33 de sábado, 28/11/2026, com `scripts/coletar_gtfs_rt.py`. O resultado foi um arquivo no formato da SMTR, medido com `scripts/validar_aovivo.py --arquivo`: a previsão é feita como se fosse 17h14, só com o que existia até ali, e comparada com as passagens que o próprio GPS mostrou nos 20 minutos seguintes.

| Medida | Resultado |
| --- | --- |
| Registros limpos | 98,8% de 105.243, de 2.120 veículos |
| Com traçado do roteiro | 99,4% dos limpos |
| Sentido do feed confere com o movimento | 97,4% dos que andaram mais de 150 m |
| Pedidos com resposta | 16.314, de 1.627 veículos em 296 linhas |
| **Dentro de 2 minutos** | **68,5%** (até 5 min: 91,3%; 5 a 10 min: 66,1%; 10 a 20 min: 43,2%) |
| Regra de bolso (1,3 min por ponto) | 33,8% |

**Por que fica abaixo dos 77,4% do histórico.** Ao vivo, 52% das previsões usam o tempo planejado do GTFS (10.448 de 20.024). Na validação do histórico, eram 9%. No histórico, o planejado acertou 60%, bem abaixo dos outros. Muitos trechos rodados hoje não têm tempo aprendido nos três sábados do histórico. O caminho para subir a nota é aprender os trechos com o próprio GPS ao vivo, acumulado dia a dia.

**Linha e traçado.** O feed não traz `servico` nem `shape_id`. Os dois saem do roteiro:
- a linha, pelo `route_id`, que é o mesmo do GTFS: 272 de 277 linhas do feed existem no roteiro;
- o traçado, pelo `trip_id` quando ele está no GTFS estático (40% dos ônibus) e, senão, pelo par `route_id` + `direction_id` quando o roteiro tem um traçado só para ele (99%). Nos 568 casos em que os dois caminhos existem, eles concordaram em todos.

## Ideias ainda não testadas

- Usar o tempo que os ônibus da frente levaram hoje nos mesmos trechos.
- Prever a espera no terminal a partir do intervalo programado.

## Como reproduzir

```bash
# 1. Roteiro e tempos por trecho (segundos)
python -m preparo.gtfs --gtfs data/bruto/referencias/gtfs_schedule.zip --saida data/modelo
python -m preparo.trechos --chegadas data/bruto/historico/chegadas-observadas-*.csv.gz

# 2. Medição honesta: treina sem o dia 21/11 e mede nele
python -m preparo.trechos \
    --chegadas data/bruto/historico/chegadas-observadas-2026-11-07.csv.gz \
               data/bruto/historico/chegadas-observadas-2026-11-14.csv.gz \
    --saida data/validacao/tempos_trecho_sem_2111.parquet
python -m scripts.validar --trechos data/validacao/tempos_trecho_sem_2111.parquet
python -m scripts.validar_rede --trechos data/validacao/tempos_trecho_sem_2111.parquet --conferir 629

# 3. Entregas e tabela do replay
python -m scripts.gerar_entregas
python -m preparo.replay
python -m scripts.gerar_eventos

# 4. Testes, incluindo a API contra os CSVs
python -m pytest
```
