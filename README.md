# BUSÃO · riobusao-buildersday

Monitor Inteligente da Mobilidade, trilha Prefeitura do Rio do Builders Day Rio (28/11/2026).

Projeto em construção. O planejamento está em [second-brain](second-brain/README.md).

## Estado

O serviço sobe e responde à rota de saúde. As rotas de previsão ainda não existem.

## Rodar com Docker

```bash
docker compose up --build
```

Depois abra <http://localhost:8000/v1/saude>. A documentação das rotas fica em <http://localhost:8000/docs>.

## Rodar sem Docker

Precisa de Python 3.11.

```bash
python3.11 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn api.app:app --reload
```

## Testes

```bash
.venv/bin/python -m pytest
```

## Configuração

As variáveis estão em [.env.example](.env.example). Valor inválido derruba o serviço na subida, com a mensagem do erro.
