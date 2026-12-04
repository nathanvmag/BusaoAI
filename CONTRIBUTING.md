# Como contribuir com o Busão AÍ

Obrigado por querer ajudar. O Busão AÍ nasceu num hackathon para responder a uma pergunta da Prefeitura do Rio: como dizer ao passageiro, em tempo real, quando o próximo ônibus chega? Toda ajuda que deixe essa resposta mais certa, mais acessível ou mais fácil de levar para outra cidade é bem-vinda.

*English speakers: issues and pull requests in English are welcome. See [README.en.md](README.en.md) for an overview.*

## Rodar na sua máquina

Com Docker:

```bash
docker compose up --build
```

Sem Docker, com Python 3.11:

```bash
python3.11 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
RELOGIO_INICIAL=2026-01-03T14:10:00Z .venv/bin/uvicorn api.app:app --reload
```

Abra <http://localhost:8000/docs> para testar as rotas. As tabelas de `data/modelo` e `data/replay` já estão no repositório, então o serviço sobe sem baixar nada. Os agentes precisam de `ANTHROPIC_API_KEY`; o resto funciona sem ela. As variáveis estão em [.env.example](.env.example).

## Testes

```bash
.venv/bin/python -m pytest -q
```

Os testes rodam sozinhos em todo pull request. Os que usam os dados brutos da organização do hackathon são pulados quando `data/bruto` não está na máquina; isso é normal.

Uma mudança de comportamento vem com teste. Os testes usam um roteiro de brinquedo, com traçados retos e distâncias redondas ([tests/conftest.py](tests/conftest.py)), para que o resultado esperado possa ser conferido de cabeça.

## As regras que o código segue

Estas regras são o que faz o Busão AÍ confiável. Um pull request que quebre alguma delas não entra, mesmo que funcione:

1. **O código calcula, o agente decide o que consultar e uma pessoa decide o que vai ao público.** Nenhum horário, minuto ou número de ônibus sai do modelo de linguagem: tudo vem das ferramentas.
2. **Nenhum aviso sem decisão humana.** O agente investigador só recomenda. O aviso só chega ao passageiro, ao mapa ou ao feed GTFS-realtime depois que um operador aceita ou ajusta.
3. **A regra de corte vale em todo lugar.** Toda conta que depende do tempo recebe `em` e só enxerga o GPS medido antes de `em` e recebido num minuto anterior a ele.
4. **Uma conta, várias saídas.** A API, os CSVs, o agente, o MCP e o feed usam a mesma função de previsão (`Previsor.prever_grupo`). Não duplique a conta.
5. **Dados pessoais protegidos.** Telefone mascarado nas rotas e nos registros, link do mapa com token aleatório. Nunca commite `.env`, chaves ou tokens.

O código, os comentários e os nomes estão em português, e a gente prefere manter assim. Mensagens de commit curtas, no presente, dizendo o que muda para quem usa ("Mapa mostra a tarifa da viagem").

## Como mandar uma mudança

1. Abra uma issue antes, se a mudança for grande, para a gente combinar o caminho.
2. Crie um branch a partir do `main` e faça o pull request para o `main`.
3. Confira que `pytest` passa e que o README continua certo.
4. Alguém do time revisa. O deploy sai da branch `production`, que só os mantenedores atualizam.

Achou uma falha de segurança? Não abra uma issue pública: fale direto com um dos mantenedores pelo GitHub.

## Onde dá para ajudar

| Tema | O que falta | Por onde começar |
| --- | --- | --- |
| Previsão | Sair de 77,4% para a meta de 90% dentro de 2 minutos | [second-brain/validacao.md](second-brain/validacao.md), `nucleo/previsao.py`, `preparo/trechos.py` |
| Feed GTFS-realtime | Ligar cada ônibus ao `trip_id` do GTFS estático; validar com o validador da MobilityData | `api/feed_gtfs_rt.py` |
| Detector | Detectar "viagem que não saiu" | `nucleo/eventos.py` |
| Passageiro | Viagens com baldeação | `api/agente_passageiro.py`, `nucleo/` |
| Ao vivo | Operação 24 horas, tolerante a queda do feed da Prefeitura | `api/aovivo.py`, `nucleo/gtfs_rt.py` |
| Acessibilidade | Testar com quem usa leitor de tela ou tem pouca visão | `api/painel/`, `api/voz.py` |
| Outras cidades | Rodar com o GTFS e o GPS de outra cidade | Veja abaixo |

### Levar para outra cidade

O Busão AÍ precisa de duas coisas: o GTFS estático da cidade e as posições dos ônibus (de preferência em GTFS-realtime). O que hoje é específico do Rio:

- os limites do município, que descartam GPS fora da cidade (`nucleo/gps.py`);
- o ponto de referência da conversão de graus para metros (`nucleo/roteiro.py`);
- o endereço do feed de posições da Prefeitura (`nucleo/gtfs_rt.py`);
- o fuso horário de America/Sao_Paulo nas respostas ao passageiro (`api/ferramentas.py`);
- a identidade visual da Prefeitura nas páginas (`api/painel/`).

Tirar esses pontos para a configuração é uma ótima primeira contribuição.

## Licença

Ao contribuir, você concorda que a sua contribuição sai sob a mesma [licença MIT](LICENSE) do projeto.
