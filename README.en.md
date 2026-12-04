# Busão AÍ · Smart Mobility Monitor for Rio de Janeiro

**Rio's buses answering on WhatsApp, by text or by voice. AI agents investigate what is going wrong on each route, and a person in operations decides what the public is told.**

*Leia em português: [README.md](README.md).*

**Live: <https://busaoai.digitalnvm.com>** · Open source under the [MIT license](LICENSE) · [How to contribute](CONTRIBUTING.md)

## Why it exists

About 3 million people a day ride public transport regulated by Rio's Municipal Transport Secretariat (SMTR), and at the stop nobody knows when the next bus will arrive. The city publishes the schedule (GTFS) and receives every bus's GPS position, but the two are not combined in real time. Delays and detours are found hours or a day later.

This is Challenge 10, "Smart Mobility Monitor", of **Desafio Rio 2025**, the City of Rio's open-innovation program. The city asks for an open-source, Python, vendor-independent solution that other cities can reuse. Busão AÍ is an open reference implementation of that challenge, started at the Builders Day Rio hackathon on Nov 28, 2026.

## What works today

- **Arrival prediction** from SMTR GPS + GTFS across 494 routes: **77.4%** of predictions within 2 minutes on a day the model never saw, against 41.4% for the organizers' baseline (the city's target is 90%). On the city's live GTFS-Realtime feed (beta): 68.5% across 16,314 requests on 296 routes.
- **A passenger assistant on WhatsApp** that works entirely by voice: voice notes are transcribed on our own server (Whisper) and answers can come back as a neural pt-BR voice note. It is built for the riders transit apps leave out: low vision, low literacy, basic phones.
- **An operations side.** A rule-based detector finds bunching, gaps, detours and delays (861 events in two days of data). A Claude investigator agent tries to disprove each event before recommending, and **no notice goes out without a human operator accepting, editing or rejecting it.**
- **A GTFS-realtime feed** with the three components the city asks for: Trip Updates (our arrival predictions), Vehicle Positions and Service Alerts (operator-approved only). It is the format Google Maps, Moovit and other apps already read.
- **A public MCP server**, so any MCP client can ask about Rio's buses.

## Try it

| What | Where |
| --- | --- |
| Ask as a passenger (text or voice) and get the live map | [/chat](https://busaoai.digitalnvm.com/chat) · try "quero ir de Copacabana para a Central, como eu vou?" |
| The operator deciding on the agent's alerts | [/operador](https://busaoai.digitalnvm.com/operador) |
| The API, with arrival prediction | [/docs](https://busaoai.digitalnvm.com/docs) |
| The GTFS-realtime feed, readable | [/gtfs-rt/trip-updates?formato=json](https://busaoai.digitalnvm.com/gtfs-rt/trip-updates?formato=json) |

In your own AI assistant:

```bash
claude mcp add --transport http busao-ai https://busaoai.digitalnvm.com/mcp
```

Then ask: "quando passa o 371 no Maracanã?" (when does the 371 pass by Maracanã?).

The public deploy runs in **replay**: it plays back real SMTR GPS from past Saturdays, and the simulated clock is shown on every screen and in every answer. A switch in the operator panel moves the whole service to the city's live feed (beta).

## How it fits together

```text
GPS of every bus + GTFS (SMTR)
            │
            ▼
   Arrival prediction (plain code, no black box)
      │                 │                    │
      ▼                 ▼                    ▼
 Passenger agent    Rule-based detector    GTFS-realtime feed
 (11 tools, voice)        │                (Trip Updates, Vehicle
      │                   ▼                 Positions, Alerts)
      │            Investigator agent
      │            (7 tools, tries to
      │             disprove itself)
      │                   │
      │                   ▼
      │            Human operator ── approved notice ──► WhatsApp, live map, feed
      ▼
 WhatsApp / live map
```

The rule shared by both agents: **code computes, the agent decides what to look up and what to say, and a person decides what goes public.** Every time, minute and bus number comes from a tool, never from the model.

Arrival prediction projects the bus's last GPS fix onto the route shape and adds the typical travel time of each segment ahead (the median over three Saturdays of history), falling back to the GTFS schedule and then to a rule of thumb. Every prediction says which source it came from, runs in milliseconds and can be checked by hand. The same function serves the API, the delivered CSVs, both agents, the MCP server and the feed.

One Python service (FastAPI) in Docker, data in Parquet read by DuckDB, state in SQLite. Agents run on Claude.

## Run it locally

```bash
docker compose up --build
```

Or with Python 3.11:

```bash
python3.11 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
RELOGIO_INICIAL=2026-01-03T14:10:00Z .venv/bin/uvicorn api.app:app --reload
.venv/bin/python -m pytest
```

The agents need `ANTHROPIC_API_KEY`; everything else works without it. Other settings are in [.env.example](.env.example).

## Known limits

- Prediction is below the city's target: 77.4% vs 90%.
- Live mode is beta and less accurate than replay.
- "Trip that never ran" is not detected yet; the other four event types are.
- Passenger routing is direct only, no transfers yet.
- The GTFS-realtime feed carries no `trip_id` in replay; live, it passes through the city feed's `trip_id`.
- WhatsApp still runs on Meta's test number, so it only reaches registered phones. The web `/chat` runs the same agent.

## Team

Daniel ([@danilevas](https://github.com/danilevas)), Nathan ([@nathanvmag](https://github.com/nathanvmag)), Nathasha ([@astronatasha](https://github.com/astronatasha)) and Vic ([@Victornrib](https://github.com/Victornrib)).

The codebase was written with Claude Code, each team member in their own session; the team set the scope, reviewed and validated. Decisions are recorded in [second-brain/](second-brain/) (in Portuguese).

Data source: SMTR, Prefeitura do Rio de Janeiro.
