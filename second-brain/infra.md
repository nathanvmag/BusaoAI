# Infra e stack

> **Como ficou de verdade (28/11, 14h30).** O servidor já tinha um nginx servindo outros sites e não tinha Docker. Para não arriscar o que roda ali, o serviço foi publicado como unidade do systemd atrás desse nginx, com certificado do certbot. O Docker continua valendo para rodar na máquina de quem desenvolve.
>
> - Endereço: <https://busaoai.digitalnvm.com>. O DNS fica no Cloudflare, com o proxy desligado.
> - Código em `/opt/busaoai/app`, ambiente Python em `/opt/busaoai/venv`.
> - Variáveis em `/etc/busaoai.env`, legível só pelo root.
> - Triagens e decisões em `/var/lib/busaoai/busao.sqlite`.
> - Serviço `busaoai` do systemd, escutando só em `127.0.0.1:8100`, com usuário próprio criado pelo systemd.
> - Publicação: push na branch `production` roda os testes no GitHub Actions e chama `/opt/busaoai/atualizar.sh` por SSH. A chave de deploy só consegue rodar esse script.
> - O arquivo do site em `/etc/nginx/sites-available/` foi alterado pelo certbot, que acrescentou o bloco HTTPS. O `deploy/nginx.conf` do repositório é a versão antes disso.

Um serviço Python só, empacotado em Docker. Nada de segunda linguagem.

## A stack

| Peça | Tecnologia | Para quê |
| --- | --- | --- |
| Linguagem | Python 3.11 | Tudo: dados, modelo, API e agente |
| Servidor web | FastAPI com Uvicorn | Rotas `/v1/...` e a página de teste dos jurados |
| Dados do modelo | Arquivos Parquet lidos com DuckDB | Roteiro, tempos por trecho e GPS do replay. Só leitura |
| Estado do sistema | Postgres | O que nasce em produção: eventos, triagens, decisões e assinaturas |
| Agente | API do Claude, modelo `claude-sonnet-5-5` | Triagem dos alertas |
| Empacotamento | Docker | A mesma imagem roda no notebook e no deploy |
| Deploy | Plataforma que publica a partir do Dockerfile do repositório | Um push no `main` publica |

## Uma regra separa os dois lugares de dados

- **Calculado antes, no notebook do time → Parquet.** Não muda enquanto o serviço roda.
- **Criado enquanto o serviço roda → Postgres.** Precisa sobreviver a um reinício.

Por isso os primeiros passos não precisam de banco: gerar os CSVs e servir previsões usa só Parquet.

## Duas fases, dois lugares

```
 NO NOTEBOOK DO TIME (roda quando os dados mudam)          NO AR (roda o tempo todo)
┌──────────────────────────────────────────────┐        ┌─────────────────────────────────────┐
│ dados brutos da organização (fora do Git)    │        │  CONTÊINER  (imagem Docker)         │
│   gtfs_schedule.zip, gps-*.jsonl.xz,         │        │                                     │
│   chegadas-observadas-*.csv.gz               │        │   FastAPI                           │
│              │                               │        │    ├─ rotas /v1/...                 │
│              ▼                               │        │    ├─ página de teste               │
│ scripts de preparo                           │        │    ├─ agente de triagem ──▶ Claude  │
│   gtfs → projeção → aprender trechos         │        │    └─ coletor ao vivo (fase 2)      │
│              │                               │        │           │                         │
│              ├──▶ data/modelo/*.parquet ─────┼─ Git ─▶│   data/modelo/*.parquet (leitura)   │
│              │                               │        │                                     │
│              └──▶ entregas/*.csv ────────────┼─ Git   └──────────────┬──────────────────────┘
└──────────────────────────────────────────────┘                       │
                                                                        ▼
                                                              Postgres gerenciado
                                                        eventos, triagens, decisões,
                                                               assinaturas
```

## O que roda dentro do contêiner

Um processo só, com quatro responsabilidades:

1. **API.** Responde às rotas descritas em [api-e-dados.md](api-e-dados.md).
2. **Página de teste.** HTML servido pelo próprio FastAPI, para o jurado testar no navegador.
3. **Agente de triagem.** Chamado pela rota de triagem. Ver [agente.md](agente.md).
4. **Coletor ao vivo.** Tarefa em segundo plano que consulta a API da SMTR a cada minuto. Só liga na fase 2.

## O que não vai para o contêiner

- Os dados brutos da organização (dezenas de MB comprimidos, milhões de registros).
- O histórico tratado dos três sábados: serve para aprender os trechos, e o resultado é a tabela pequena `tempos_trecho`.
- Os scripts de preparo e de medição.

## Arquivos de dados

| Arquivo | Conteúdo | No Git? | Na imagem? |
| --- | --- | --- | --- |
| `data/bruto/` | Arquivos da organização | Não (`.gitignore`) | Não |
| `data/modelo/tracado_pontos.parquet` | Roteiro: pontos em ordem por traçado | Sim | Sim |
| `data/modelo/tracado_vertices.parquet` | Desenho dos traçados | Sim | Sim |
| `data/modelo/tempos_trecho.parquet` | Tempo típico por trecho | Sim | Sim |
| `data/replay/posicoes.parquet` | GPS limpo das linhas da demo | Sim | Sim |
| `entregas/*.csv` | Os CSVs do hackathon | Sim | Não precisa |

O GitHub recusa arquivo acima de 100 MB. Se o replay da rede inteira passar disso, a demo usa um recorte de linhas.

## Memória

O serviço não carrega tudo na memória. O DuckDB consulta o Parquet e traz só as linhas pedidas (uma linha de ônibus, uma janela de minutos). Isso permite rodar numa instância pequena.

## Variáveis de ambiente

| Variável | Para quê | Exemplo |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | Chave da API do Claude | Só no painel do deploy, nunca no Git |
| `DATABASE_URL` | Conexão com o Postgres | Fornecida pela plataforma |
| `FONTE` | De onde vêm as posições | `replay` ou `aovivo` |
| `RELOGIO_INICIAL` | Instante simulado inicial do replay, em UTC | `2026-01-03T14:10:00Z` |
| `OPERADOR_TOKEN` | Senha da tela do operador | Enviada aos jurados por canal privado |
| `TRIAGENS_POR_HORA` | Teto de chamadas ao agente | `60` |

O repositório é público. Um arquivo `.env.example` lista as variáveis sem valores; o `.env` real fica no `.gitignore`.

## Rodar no notebook

Dois contêineres, sobem juntos com Docker Compose: o serviço e um Postgres local.

```yaml
# docker-compose.yml (rascunho)
services:
  api:
    build: .
    ports: ["8000:8000"]
    env_file: .env
    depends_on: [db]
  db:
    image: postgres:16
    environment:
      POSTGRES_PASSWORD: local
    ports: ["5432:5432"]
```

```dockerfile
# Dockerfile (rascunho)
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["sh", "-c", "uvicorn api.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
```

## Deploy

Decisão: servidor próprio na Hostinger, com acesso por SSH e publicação automática a cada push no `main`.

1. O servidor roda Docker e Docker Compose: o serviço e o Postgres, os mesmos dois contêineres do notebook.
2. Um fluxo do GitHub Actions entra por SSH, atualiza o código e reconstrói os contêineres.
3. A chave SSH, a chave da API do Claude e as demais variáveis ficam nos segredos do repositório no GitHub, nunca em arquivo.
4. Um domínio ou IP com HTTPS aponta para o serviço.

Pontos a confirmar antes de montar:

- O plano precisa ser um VPS. Hospedagem compartilhada não roda Docker nem um serviço Python de longa duração.
- A porta do serviço precisa estar liberada, de preferência atrás de um proxy com HTTPS.
- O serviço tem de ficar no ar até o fim da avaliação dos jurados.

Fica para depois do modelo, mas não para a última hora: as regras desclassificam entrega sem deploy funcional às 17h30.

## Replay e ao vivo

| | Replay (fase 1) | Ao vivo (fase 2) |
| --- | --- | --- |
| `FONTE` | `replay` | `aovivo` |
| Posições vêm de | `data/replay/posicoes.parquet` | Coletor que chama a API da SMTR a cada minuto |
| Instante `em` | Relógio simulado, visível na tela | Agora |
| Serve para | Medir a nota e demonstrar com dados conhecidos | Mostrar os ônibus de agora |

O resto do código é o mesmo nos dois modos. Ao vivo, uma amostra mostrou que parte grande dos registros chega sem traçado válido, então a ligação pela linha e pela posição precisa existir antes de ligar esse modo.

## Proteções

- **Saúde:** `GET /v1/saude` devolve a fonte, a janela de dados e o instante simulado. É a prova de que o serviço calcula em cima de dados.
- **Gasto:** teto de triagens por hora e limite de gasto na conta da API.
- **Operador:** a tela de decisão pede o `OPERADOR_TOKEN`; as rotas de consulta são abertas.
- **Reinício:** o que está no Postgres sobrevive; o que está em Parquet vem da imagem.

## Ordem para subir

1. Serviço mínimo com `/v1/saude` e Dockerfile. Publicar e abrir o link.
2. Tabelas do modelo em Parquet e rota de previsão.
3. Postgres e as rotas que gravam: eventos, triagem e decisão.
4. Coletor ao vivo, se sobrar tempo.

O passo 1 vem antes de qualquer modelo: é o que garante que o deploy funciona enquanto ainda há tempo para corrigir.
