# API de dados e agente — Monitor da Mobilidade

Este documento cobre só duas coisas: **como tratar os dados e expor isso numa API**, e **onde o agente entra**. Tela e produto ficam para depois.

## Em uma frase

O código trata os dados e responde perguntas exatas ("onde está o ônibus X às 11h10?"). O agente não lê GPS: ele **faz essas perguntas à API**, decide e explica.

## As camadas

```
 arquivos brutos            preparo (roda 1 vez)         tabelas tratadas          API                agente
┌──────────────────┐      ┌──────────────────────┐     ┌──────────────────┐    ┌────────────┐    ┌──────────────┐
│ gtfs_schedule.zip│ ───▶ │ gtfs.py              │ ──▶ │ tracado_pontos   │    │            │    │              │
│ gps-*.jsonl.xz   │ ───▶ │ gps.py  (limpa)      │ ──▶ │ posicoes         │ ─▶ │  /v1/...   │ ◀─ │ ferramentas  │
│                  │      │ projecao.py          │     │ (no traçado)     │    │  (consulta │    │ = chamadas   │
│ chegadas-*.csv.gz│ ───▶ │ trechos.py (aprende) │ ──▶ │ tempos_trecho    │    │   com `em`)│    │   à API      │
└──────────────────┘      └──────────────────────┘     └──────────────────┘    └────────────┘    └──────────────┘
```

Regra de ouro: **1,8 milhão de registros nunca entram no modelo de linguagem.** O código calcula; o agente consulta resultados pequenos.

## Tabelas tratadas

Quatro tabelas, salvas em Parquet numa pasta `data/` fora do Git.

### `tracado_pontos` — o roteiro (vem do GTFS)

Uma linha por ponto de cada traçado. É o "mapa" que todo o resto consulta.

| Coluna | Exemplo | De onde vem |
| --- | --- | --- |
| `shape_id` | `pttw` | `trips.txt` |
| `servico` | `629` | `trips.trip_short_name` |
| `direction_id`, `destino` | `0`, `Saens Peña` | `trips.txt` |
| `stop_sequence` | `29` | `stop_times.txt` |
| `stop_id`, `stop_name` | `3073O00033C1`, `Carioca Shopping` | `stop_times.txt` + `stops.txt` |
| `dist_m` | `8412.0` | `stop_times.shape_dist_traveled` (já em metros) |

O `stop_times.txt` tem 85 MB porque repete os pontos para cada viagem. Basta **uma viagem por `shape_id`**: fica com cerca de 961 traçados e dezenas de milhares de linhas.

### `tracado_vertices` — o desenho na rua (vem do GTFS)

`shape_id`, `seq`, `lat`, `lon`, `dist_m`, direto de `shapes.txt`. Serve para projetar o GPS no traçado.

### `posicoes` — o GPS limpo e projetado

Uma linha por registro de GPS que sobreviveu à limpeza.

| Coluna | O que é |
| --- | --- |
| `id_veiculo`, `servico`, `shape_id` | Do registro original |
| `datetime` | Quando o ônibus mediu (UTC) |
| `minuto_utc` | Quando o servidor recebeu (UTC) |
| `lat`, `lon` | Posição |
| `dist_m` | Metros percorridos no traçado (nulo se não deu para projetar) |
| `fora_m` | Distância até o traçado; acima de 60 m o registro não conta para chegada |

### `tempos_trecho` — o que o histórico ensinou

Uma linha por trecho entre dois pontos seguidos de um traçado.

| Coluna | O que é |
| --- | --- |
| `shape_id`, `seq_de`, `seq_para` | O trecho |
| `mediana_s`, `p25_s`, `p75_s` | Tempo típico, em segundos |
| `n` | Quantas passagens entraram na conta |

Sai das chegadas observadas do histórico: tempo entre chegadas seguidas do mesmo veículo no mesmo traçado.

## Tratamento, função por função

| Módulo | Função | Entra | Sai |
| --- | --- | --- | --- |
| `gtfs.py` | `montar_tracados(zip)` | `gtfs_schedule.zip` | `tracado_pontos`, `tracado_vertices` |
| `gps.py` | `ler_gps(arquivos)` | `.jsonl.gz` / `.jsonl.xz` | Linhas cruas com `minuto_utc` |
| `gps.py` | `limpar(df)` | Linhas cruas | Sem repetidos, sem relógio errado, sem fora do município |
| `projecao.py` | `projetar(df, vertices)` | GPS limpo | `posicoes` com `dist_m` e `fora_m` |
| `trechos.py` | `aprender(chegadas)` | Chegadas do histórico | `tempos_trecho` |
| `previsao.py` | `prever(veiculo, stop_id, em)` | Tabelas acima | Instante previsto e de onde veio a conta |
| `previsao.py` | `responder_pedidos(csv, saida)` | `pedidos-de-previsao.csv` | CSV de entrega |
| `eventos.py` | `detectar(servico, em)` | `posicoes`, `tracado_pontos` | Lista de eventos com evidência |

Regras de limpeza, na ordem:

1. Descartar registro idêntico repetido.
2. Para o mesmo veículo e mesmo `datetime`, ficar com um.
3. Descartar relógio errado: `datetime` mais de 10 minutos antes ou 2 minutos depois do `minuto_utc`.
4. Descartar posição fora do município.
5. Não usar o campo `velocidade` (unidade não documentada, valores até 999).
6. Tratar `servico`, `stop_id` e `id_veiculo` sempre como texto (linha `006` perde os zeros se virar número).

## A API

Toda consulta recebe o parâmetro **`em`**: o instante simulado, em UTC. A API só enxerga registros com `datetime < em` **e** `minuto_utc < em`. Isso aplica a regra de corte do desafio num lugar só, e é o que torna o replay honesto.

| Método e caminho | Para que serve | Devolve |
| --- | --- | --- |
| `GET /v1/saude` | Ver se está no ar | Janela de dados carregada |
| `GET /v1/linhas` | Listar linhas | `servico`, nome, traçados |
| `GET /v1/tracados/{shape_id}/pontos` | Roteiro de um traçado | Pontos em ordem, com `dist_m` |
| `GET /v1/veiculos?servico=&em=` | Onde estão os ônibus da linha | Última posição de cada um, já no traçado |
| `GET /v1/veiculos/{id}/trajeto?de=&ate=` | Por onde um ônibus passou | Série de posições |
| `GET /v1/pontos/{stop_id}/passagens?servico=&de=&ate=` | Intervalos num ponto | Passagens e intervalo entre elas |
| `GET /v1/previsoes?stop_id=&servico=&em=` | Próximos ônibus no ponto | Lista de previsões com origem da conta |
| `POST /v1/previsoes/lote` | Responder um CSV de pedidos | CSV de entrega |
| `GET /v1/eventos?servico=&em=` | Alertas candidatos | Eventos com evidência e confiança |
| `POST /v1/eventos/{id}/triagem` | Rodar o agente num evento | Recomendação do agente |
| `POST /v1/eventos/{id}/decisao` | Operador decide | Decisão gravada |
| `GET /v1/decisoes` | Histórico | Linhas no formato de `decisoes.csv` |

Exemplo de resposta de previsão. O campo `origem` diz qual método respondeu, o que deixa a conta auditável:

```json
{
  "em": "2026-11-21T13:20:00Z",
  "stop_id": "25f9",
  "previsoes": [
    {
      "id_veiculo": "B27075",
      "servico": "629",
      "chegada_prevista": "2026-11-21T13:24:05Z",
      "minutos": 4.1,
      "pontos_a_frente": 7,
      "origem": "trechos",
      "ultimo_gps": "2026-11-21T13:19:41Z"
    }
  ]
}
```

`origem` pode ser `trechos` (mediana por trecho), `linha` (mediana da linha) ou `regra` (1,3 minuto por ponto).

## Onde o agente entra

Há dois agentes diferentes nesta história. Não confundir.

### Agente 1: o que ajuda vocês a programar

É a ferramenta de IA que escreve código com o time. As regras liberam ("Ferramentas de IA liberadas"), e o README obrigatório pede uma linha sobre **como a IA foi usada para construir**. Ele não faz parte do produto.

### Agente 2: o agente de triagem, que vai no produto

É o Nível 3 do desafio e vale os 20 pontos de Fluxo Agêntico. O detalhamento completo está em [agente.md](agente.md); aqui fica só o resumo.

**O que ele não faz:** não limpa GPS, não projeta posição, não calcula previsão. Isso é código.

**O que ele faz:** recebe um alerta do detector, investiga usando a API e decide se vale avisar o passageiro.

Ferramentas do agente (cada uma é uma chamada à API acima):

| Ferramenta | Chama | Responde à pergunta |
| --- | --- | --- |
| `consultar_passagens` | `/v1/pontos/{stop_id}/passagens` | Esse intervalo é anormal para este ponto? |
| `consultar_veiculos` | `/v1/veiculos` | Tem outro ônibus a caminho? |
| `consultar_previsao` | `/v1/previsoes` | Em quantos minutos chega o próximo? |
| `consultar_trajeto` | `/v1/veiculos/{id}/trajeto` | O ônibus saiu mesmo do traçado ou é ruído? |
| `consultar_roteiro` | `/v1/tracados/{shape_id}/pontos` | Quais pontos são afetados? |

O laço, passo a passo:

1. O detector por regras gera um evento (por exemplo: "buraco de 31 min na linha 371").
2. O agente recebe o evento e **escolhe** quais ferramentas chamar.
3. Ele confere a própria conclusão com uma segunda consulta (por exemplo: tem ônibus chegando?).
4. Devolve um resultado estruturado: `confianca_triagem`, `recomendacao` (`avisar` ou `nao_avisar`), `texto_sugerido`, `justificativa`.
5. O operador aceita, rejeita ou ajusta. A decisão é gravada com hora e nome.
6. Cada chamada de ferramenta fica registrada, para a decisão ser rastreável.

A saída do passo 4 tem exatamente as colunas de `referencias/modelo-decisoes.csv`, então o `decisoes.csv` sai direto do registro.

### Por que isso atende às regras

| Exigência | Como este desenho atende |
| --- | --- |
| "A IA usa ferramentas ou dados, decide os passos" | O agente escolhe quais consultas fazer; não é sequência fixa |
| "O agente confere o próprio resultado" (nota 4) | Passo 3 |
| "Sabe quando chamar o humano" (nota 5) | Todo aviso ao público passa pelo operador |
| "Cada decisão é rastreável" (nota 5) | Registro das chamadas de ferramenta e da decisão |
| "Modelo diferente na triagem" | Detector é regra; triagem é modelo de linguagem. Registrar os dois em cada linha |
| "Resultado fixo no código desclassifica" | A API calcula a partir dos dados e do `em` |

### Escolha técnica do agente

- **Onde roda:** dentro do próprio serviço de vocês, com a API de mensagens do Claude e uso de ferramentas. As ferramentas são funções do mesmo processo, e os jurados leem o laço no repositório.
- **Modelo:** `claude-sonnet-5-5`.
- **Saída:** estruturada, validada por esquema, para nunca gravar uma linha quebrada no `decisoes.csv`.
- Ao implementar, conferir a forma exata das chamadas na documentação do SDK em vez de escrever de memória.

## Conferir a API contra os CSVs

A rota `/v1/previsoes` e o gerador dos CSVs chamam a **mesma função** `prever(veiculo, stop_id, em)`. Não existem duas implementações. O teste:

1. Pegar uma amostra de linhas do `pedidos-de-previsao.csv`.
2. Para cada uma, chamar a API com `em` igual ao `feita_em` do pedido.
3. Comparar com a `chegada_prevista` do CSV entregue. Tem que ser idêntico.

Esse teste também é a prova de que o deploy calcula de verdade, e não devolve resultado fixo.

## Onde as tabelas ficam

Parquet em `data/`, consultado com DuckDB direto do Python. Não há servidor de banco.

| Tabela | Tamanho esperado | Vai no deploy? |
| --- | --- | --- |
| `tracado_pontos`, `tracado_vertices` | Pequenas | Sim |
| `tempos_trecho` | Pequena | Sim, é o modelo |
| `posicoes` dos casos e das linhas da demo | Média | Sim |
| `posicoes` do histórico | Grande | Não, só para treinar localmente |

## Estrutura de pastas sugerida

```
monitor-mobilidade/
├── README.md               # itens obrigatórios do hackathon
├── data/                   # no .gitignore: brutos e Parquet
├── preparo/
│   ├── gtfs.py
│   ├── gps.py
│   ├── projecao.py
│   └── trechos.py
├── nucleo/
│   ├── previsao.py
│   └── eventos.py
├── api/
│   └── app.py              # rotas /v1/...
├── agente/
│   ├── ferramentas.py      # as 5 consultas
│   └── triagem.py          # o laço e o registro
├── entregas/
│   ├── previsoes-caso-principal.csv
│   ├── previsoes-caso-adicional.csv
│   ├── eventos.csv
│   └── decisoes.csv
└── scripts/
    └── gerar_entregas.py   # um comando regenera os CSVs
```

## Ordem de construção

1. `gtfs.py`: gerar `tracado_pontos` e `tracado_vertices`. Conferir com a linha 629 (`pttw`: 102 pontos, 30,1 km).
2. `gps.py`: ler e limpar o exemplo da 629. Conferir 12.460 registros de 35 veículos antes da limpeza.
3. `previsao.py` com a regra de 1,3 minuto por ponto, e gerar os dois CSVs. **Primeira entrega pelo formulário.**
4. `projecao.py` e `trechos.py`: aprender no histórico e medir nos exemplos com `avaliar_previsao.py`.
5. `api/app.py`: expor o que já existe, sempre com `em`.
6. `eventos.py`: comboio e buraco primeiro, que saem das passagens por ponto.
7. `agente/`: ferramentas, laço e registro.

## Fatos conferidos nos dados

- `stop_times.txt` e `shapes.txt` já trazem `shape_dist_traveled` em metros; não é preciso calcular a distância dos pontos.
- Os pedidos de um veículo vêm na ordem dos pontos à frente (sequências 29 a 43 no exemplo da 629).
- `direction_id` vem nulo em 100% dos registros da 629 e da 371; o sentido sai do `shape_id`.
- `minuto_utc` é o início do minuto de recebimento.
- Use Python 3.9 ou mais novo: os scripts da organização não rodam no 3.8.

O que ainda **não** foi medido: a nota que o método por trechos atinge. Isso só aparece ao rodar o passo 4.
