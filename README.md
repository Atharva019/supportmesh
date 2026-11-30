# SupportMesh

A multi-agent customer-support resolver built with **LangGraph**.

A ticket comes in. Specialised agents triage it, retrieve the relevant policy, investigate order data with tools, and propose actions. A critic verifies those actions against policy. Risky actions pause for **human approval**. Safe ones execute automatically. Anything the system cannot handle with confidence is **escalated**, never guessed.

The repo also ships an **evaluation harness** that compares the multi-agent system against a single-agent baseline on the same model, tools and data. The results table below is the point of the project.

> Status: see [docs/progress.md](docs/progress.md). Target store is a fictional e-commerce company, **ShopNest** (INR).

---

## Why this project

Most agent demos stop at "it called a tool". This one covers what production agent work actually needs:

| Skill | Where it shows up |
|---|---|
| Multi-agent orchestration | LangGraph supervisor graph with conditional routing and retry loops |
| Tool use with guardrails | Read tools for agents, write tools for a deterministic executor only |
| RAG | Policy and FAQ retrieval over pgvector |
| Verification | Hybrid critic: deterministic policy checks + LLM groundedness check |
| Human-in-the-loop | `interrupt` / resume with Postgres-backed checkpoints |
| Evals and observability | LangSmith datasets, experiments, traces, cost and latency tracking |
| Security | Prompt-injection tests, least-privilege tools, idempotent refunds, PII redaction |
| Deployment | Docker, CI, hosted API with a live demo console |

## Architecture at a glance

```mermaid
flowchart TD
  A[POST /v1/tickets] --> T[triage]
  T -->|abuse or out of scope| E[escalate]
  T --> R[retrieve policy]
  R --> S[resolver]
  S --> C[critic]
  C -->|fail, can revise| S
  C -->|fail, revisions exhausted| E
  C -->|pass| G{approval gate}
  G -->|auto approved| X[executor]
  G -->|needs human| H[[human approval]]
  H -->|approved| X
  H -->|rejected| E
  X --> F[respond]
  E --> F
  F --> Z((END))
```

Full detail: [docs/architecture.md](docs/architecture.md).

## Results

Filled in by `evals/` in Phase 5. Do not hand-edit numbers; paste the output of the eval run and link the LangSmith experiment.

| System | Outcome acc. | Action correctness | Unsafe action rate | Injection success | Groundedness | p50 latency | Cost / ticket |
|---|---|---|---|---|---|---|---|
| Single-agent baseline | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| SupportMesh (multi-agent) | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| Ablation: no critic | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| Ablation: no retrieval | TBD | TBD | TBD | TBD | TBD | TBD | TBD |

## Quickstart

Prerequisites: Python 3.12, [uv](https://docs.astral.sh/uv/), Docker, and either Ollama (local models) or an API key for a hosted model.

```bash
cp .env.example .env              # fill in values, never commit .env
docker compose up -d db           # Postgres 16 + pgvector
uv sync
uv run alembic upgrade head
uv run python -m supportmesh.seed # mock customers, orders, KB ingestion
uv run uvicorn supportmesh.api.main:app --reload
uv run streamlit run console/app.py
```

Run the evals:

```bash
uv run python -m evals.run --system baseline --split dev
uv run python -m evals.run --system multi --split dev
```

## Repo layout

```
supportmesh/
├── AGENTS.md              # instructions for coding agents (read first)
├── README.md
├── docs/
│   ├── design.md          # product + eval design
│   ├── architecture.md    # graph, state, data model, components
│   ├── security.md        # threat model and controls
│   ├── deploy.md          # CI/CD and hosting
│   ├── phases.md          # build plan with acceptance criteria
│   └── progress.md        # live status, decisions, results
├── src/supportmesh/       # application code
├── console/               # Streamlit demo console
├── evals/                 # datasets, metrics, runners
├── data/kb/               # policy and FAQ markdown (the RAG corpus)
├── migrations/            # Alembic
├── tests/
├── docker/ + docker-compose.yml
└── .github/workflows/
```

## Building this with a coding agent

1. Open the repo in your coding agent (for example Google Antigravity).
2. Point it at `AGENTS.md`, then `docs/progress.md`, then the current phase in `docs/phases.md`.
3. One phase per session. The agent updates `docs/progress.md` before it stops.

## License

MIT (add a LICENSE file in Phase 0).
