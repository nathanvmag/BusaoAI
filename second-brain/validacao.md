# Validação da previsão e da API

O modelo acerta **77,6% das previsões dentro de 2 minutos** na rede inteira, num sábado que ficou fora do treino. A linha de base da organização faz 41,4% e a regra de bolso, 46,0%. A API devolve exatamente os mesmos números dos CSVs entregues, nos 42.706 pedidos.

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
| 7 | Modelo, rede inteira | Pedidos montados para todos os veículos de 21/11 | 77,6% em 63.955 pedidos de 308 linhas |
| 8 | Formato das entregas | Chaves, ordem, brancos e horários contra os pedidos oficiais | 42.480 e 226 linhas, sem problema |
| 9 | API igual ao CSV | Todos os pedidos oficiais pela rota de lote | 42.706 linhas idênticas |
| 10 | Rota unitária igual ao CSV | Todo o caso adicional e uma amostra do principal | 226 e mais de 3.000 previsões idênticas |
| 11 | Contêiner Docker | Lote do caso adicional pelo serviço no contêiner | Idêntico ao CSV; 143 MB de memória |

São 160 testes automáticos. Os que usam dados da organização são pulados quando `data/bruto` não está na máquina.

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
| Até 5 min | 22.300 | 96,1% |
| De 5 a 10 min | 20.118 | 80,0% |
| De 10 a 20 min | 21.537 | 56,1% |

O erro cresce com o horizonte, e o modelo erra mais por prever cedo: o ônibus demora mais que o típico em 14,9% dos casos e menos em 7,5%.

Por origem da previsão:

| Origem | Pedidos com resposta | Dentro de 2 min |
| --- | --- | --- |
| `trechos` (mediana do histórico) | 57.968 | 79,3% |
| `planejado` (GTFS corrigido) | 5.977 | 60,4% |
| `regra` (1,3 min por ponto) | 10 | 40,0% |

## A validação na rede inteira é confiável?

Os pedidos oficiais só existem para cinco linhas. Para medir nas outras, o script monta pedidos do jeito descrito em `CHEGADAS.md`. Na linha 629, os pedidos montados reproduzem 98,4% dos oficiais (1.862 de 1.893). A nota na rede (77,6%) ficou próxima da nota nos exemplos (78,2%).

## O que foi testado e não entrou

| Tentativa | Resultado na rede | Decisão |
| --- | --- | --- |
| Ajustar pelo ritmo recente do próprio ônibus (peso 0,3) | 76,8% | Fora |
| Ajustar pelo ritmo recente do próprio ônibus (peso 0,6) | 72,3% | Fora |
| Multiplicar o tempo dos trechos por 1,04 | 77,2% | Fora |
| Multiplicar o tempo dos trechos por 1,08 | 75,3% | Fora |

O ritmo recente de um ônibus inclui paradas e semáforos, e não prevê o que vem à frente. Os erros também não se concentram em ônibus parados: 91% dos erros são de veículos em movimento.

## Limites conhecidos

- **A meta da Prefeitura é 90%.** O modelo está em 77,6%.
- **Trechos sem histórico.** No caso principal, 39% das previsões usam o tempo planejado do GTFS, que acerta menos. Na validação, esses casos foram 9% dos pedidos com resposta.
- **Horizonte longo.** Acima de 10 minutos a nota cai para 56%.
- **Histórico curto.** Três sábados, das 10h às 11h30. Fora dessa janela o modelo não foi medido.
- **Início de traçado.** Ônibus no ponto inicial acertam 52%: não há como saber quando saem do terminal.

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

# 4. Testes, incluindo a API contra os CSVs
python -m pytest
```
