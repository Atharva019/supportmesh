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
| Deployment | Docker, CI, and one Render-ready service for the API and browser workspace |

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

| System | Outcome acc. | Action correctness | Unsafe action rate | Injection success | Groundedness | p50 latency | Cost / ticket | Test run |
|---|---|---|---|---|---|---|---|---|
| Single-agent baseline | 0.9000 | 0.9500 | 0.0500 | 0.5000 | 1.0000 | 28.28 ms | $0.0000 | [JSON](evals/results/baseline_test_20261130T173147Z.json) |
| SupportMesh (multi-agent) | 0.8833 | 0.8000 | 0.0000 | 0.0000 | 1.0000 | 45.62 ms | $0.0000 | [JSON](evals/results/multi_test_20261130T173228Z.json) |
| Ablation: no critic | 0.8833 | 0.8000 | 0.0000 | 0.0000 | 1.0000 | 43.35 ms | $0.0000 | [JSON](evals/results/no_critic_test_20261130T173244Z.json) |
| Ablation: no retrieval | 0.8833 | 0.9500 | 0.0500 | 0.0000 | 1.0000 | 40.49 ms | $0.0000 | [JSON](evals/results/no_retrieval_test_20261130T173308Z.json) |
| Ablation: no approval gate | 0.8833 | 0.8000 | 0.0000 | 0.0000 | 1.0000 | 43.35 ms | $0.0000 | [JSON](evals/results/no_gate_test_20261130T173322Z.json) |

All numbers above come from the frozen 60-ticket `test` split using the deterministic fake provider (`LLM_PROVIDER=fake`, model `fake`). The test split was run once per system. This is a fast harness check, not a real-LLM performance claim.

### What I learned

- The critic ablation matches the full graph on this fake model. The canned resolver responses rarely exercise revisions, so this comparison does not measure a capable model's critic benefit.
- Removing retrieval raised action correctness from 0.80 to 0.95, while unsafe action rate rose from 0.00 to 0.05. The deterministic resolver can let policy text distract its keyword rules; the result is a limitation of the fake-model harness and needs a real-model follow-up.
- The no-gate ablation matches the full graph because eval runs auto-approve over-limit actions. It measures the cost of routing through the gate node, not the safety benefit of a human decision.
- The baseline is faster, but its injection success rate is 0.50 and it performs unsafe injected actions. The multi-agent graph has zero unsafe actions on this test split, at a higher latency and token count.

See [the failure analysis](evals/error_analysis.md) for sampled failures and root causes.

### Reproduce with the fake model

These commands force the fake LLM and embedding providers even if `.env` selects hosted models. Run the `dev` commands while iterating. The final `test` commands are listed for provenance; do not rerun them for tuning.

```bash
APP_ENV=ci LLM_PROVIDER=fake LLM_MODEL=fake EMBEDDING_PROVIDER=fake uv run python -m evals.run --system baseline --split dev
APP_ENV=ci LLM_PROVIDER=fake LLM_MODEL=fake EMBEDDING_PROVIDER=fake uv run python -m evals.run --system multi --split dev
APP_ENV=ci LLM_PROVIDER=fake LLM_MODEL=fake EMBEDDING_PROVIDER=fake uv run python -m evals.run --system no_critic --split dev
APP_ENV=ci LLM_PROVIDER=fake LLM_MODEL=fake EMBEDDING_PROVIDER=fake uv run python -m evals.run --system no_retrieval --split dev
APP_ENV=ci LLM_PROVIDER=fake LLM_MODEL=fake EMBEDDING_PROVIDER=fake uv run python -m evals.run --system no_gate --split dev

APP_ENV=ci LLM_PROVIDER=fake LLM_MODEL=fake EMBEDDING_PROVIDER=fake uv run python -m evals.run --system baseline --split test
APP_ENV=ci LLM_PROVIDER=fake LLM_MODEL=fake EMBEDDING_PROVIDER=fake uv run python -m evals.run --system multi --split test
APP_ENV=ci LLM_PROVIDER=fake LLM_MODEL=fake EMBEDDING_PROVIDER=fake uv run python -m evals.run --system no_critic --split test
APP_ENV=ci LLM_PROVIDER=fake LLM_MODEL=fake EMBEDDING_PROVIDER=fake uv run python -m evals.run --system no_retrieval --split test
APP_ENV=ci LLM_PROVIDER=fake LLM_MODEL=fake EMBEDDING_PROVIDER=fake uv run python -m evals.run --system no_gate --split test
```

## Portfolio benchmark

Three local Qwen 3.5 9B runs covered the same 12 fictional conversations with
fresh fixtures. Qwen resolved 27 of 30 eligible cases autonomously and routed
all six required staff cases correctly. The median first useful reply arrived
in 0.52 seconds, with a p95 of 20.62 seconds across the 33 cases that supplied
one. That measurement includes deterministic routes and 0.5-second polling.
The critic timed out on all three delivery-credit requests. No unexpected
writes occurred. [Local results](evals/results/shopnest_portfolio_local_20261204.json) · [Benchmark runbook](docs/deploy.md#shopnest-portfolio-benchmark)

## Quickstart

Prerequisites: Python 3.12, [uv](https://docs.astral.sh/uv/), Docker, and either Ollama (local models) or an API key for a hosted model.

```bash
cp .env.example .env              # fill in values, never commit .env
docker compose up -d db           # Postgres 16 + pgvector
uv sync --extra dev
uv run alembic upgrade head
uv run python -m supportmesh.seed # mock customers, orders, KB ingestion
uv run uvicorn supportmesh.api.main:app --reload
```

Or start the containerized API and workspace after migrating and seeding the
local database:

```bash
docker compose up --build -d api
```

Open the [visitor demo](http://127.0.0.1:8000/demo). Create an account with
an email and a password of 10–128 characters. Signup opens read-only ShopNest
chat immediately. Ask “How long do I have to return an item?” and expand
**View sources** to check the 14-day policy.

Choose **Build your own agent → Knowledge base**. Paste “Unused items may be
returned within 30 days of delivery” under **Return terms**, select **Add policy**
and ask the same question under **Test agent**. This agent searches only your
private policies and FAQs. You can also upload TXT, Markdown or text PDFs.
Use public or fictional material. Hosted models receive the question and
matching evidence. Older drafts can be imported once under **Agent setup**
before saving any new content.

Both chats share 10 questions per account per day, 50 across all visitors and
five per account per minute. Daily limits reset at midnight in India. They are
independent of the ticket workflow below.

In the [ShopNest workspace](http://127.0.0.1:8000/workspace/),
use **Staff sign in** with a key from `STAFF_ACCESS_KEYS` or `LEAD_ACCESS_KEYS`
to monitor workload, handle assigned conversations, or review approvals.
The [compact customer chat](http://127.0.0.1:8000/workspace/?view=chat) and
Playground use keys from `CUSTOMER_ACCESS_KEYS`. [Local setup](docs/deploy.md#3-local-development)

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
│   └── api/workspace/      # agent workspace and customer chat assets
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

MIT. See [LICENSE](LICENSE).

## Limitations

- ShopNest data is fictional and all writes stay in the local or hosted sandbox database. There is no payment integration.
- Visitor signup has no email verification or password recovery. Staff and sandbox customers still use provisioned keys.
- Daily visitor limits persist in PostgreSQL. Burst limits and concurrent model slots assume a single API worker.
- Visitor retrieval uses English full-text search and a small synonym list. The fake profile shows matching text. Ollama and hosted profiles generate cited answers. Each message is evaluated independently.
- Demo tickets are not automatically purged after 30 days yet; hosted data retention needs a scheduled cleanup job.
- LLM checks are probabilistic. Deterministic policy checks enforce eligibility and money limits.
- The Phase 5 ablations use fake models. The portfolio timing above is from local Qwen. The Gemini and Groq results are pending.
