# Progress

> The coding agent updates this file at the end of **every** session. Keep entries short and factual. Do not delete history; append.

## Current status

- **Current phase:** 5 (complete)
- **Last updated:** 2026-11-30
- **Blocked on:** nothing

## Next action

Wait for approval before starting Phase 6: Console, hardening and deploy.

## Phase checklist

### Phase 0: Scaffold and tooling
- [x] Repo layout, `pyproject.toml`, uv, Ruff, Pyright, pytest
- [x] `.gitignore`, `.env.example`, pre-commit with secret scan, LICENSE
- [x] `config.py`, JSON logging
- [x] docker compose Postgres + pgvector, Alembic initialised
- [x] `/v1/health` + test
- [ ] CI green (workflow `.github/workflows/ci.yml` created; awaiting push to GitHub)

### Phase 1: Domain data, tools and policy
- [x] Models and migrations
- [x] Deterministic seed
- [x] KB markdown with messy cases + ingestion + retriever
- [x] `policy.py` with boundary tests
- [x] Read and write tools (scoped, idempotent)
- [x] Redactor with tests

### Phase 2: Baseline and eval harness
- [x] `llm.py` provider-agnostic factory
- [x] `baseline.py`
- [x] 100-ticket dataset, dev/test split
- [x] Metrics + unit tests
- [x] `evals/run.py` with sandbox reset
- [x] Baseline numbers recorded
- [x] Test split frozen (checksum test)

### Phase 3: Multi-agent graph
- [x] State, prompts (versioned)
- [x] triage, retrieve, resolver, critic, gate, executor, respond, escalate
- [x] Graph routing + budgets + fail-closed
- [x] Architecture test: write-tool import rule
- [x] Node and route tests (fake models)
- [x] `evals.run --system multi` works on dev

### Phase 4: HITL, persistence, API
- [x] Postgres checkpointer
- [x] Interrupt and resume
- [x] Endpoints + auth + rate limits + size caps
- [x] Audit trail
- [x] Restart-then-approve integration test
- [x] Double-approve test

### Phase 5: Evaluate and iterate
- [x] Baseline, multi, ablations on dev
- [x] Final run on test (once per system)
- [x] Error analysis written (`evals/error_analysis.md`)
- [x] README results table filled with run links

### Phase 6: Console, hardening, deploy
- [ ] Streamlit console
- [ ] Dockerfile + deploy workflow
- [ ] Hosted demo + smoke test
- [ ] Security checklist verified
- [ ] README polish + demo recording

## Decisions log

| Date | Decision | Reason |
|---|---|---|
| 2026-11-29 | Non-refundable tags (`final_sale`, `digital`, `gift_card`) block refunds even on damaged claims | Fail-closed interpretation of `docs/design.md` §4.1 |
| 2026-11-29 | `shipments` table added alongside `orders`; `kb_chunks.embedding` uses `Vector(384)` | Supports `get_shipment_status` and `bge-small-en-v1.5` / `FakeEmbedder` |
| 2026-11-29 | `EMBEDDING_PROVIDER=fake` default in `config.py` (with `ollama` supported) | Allows offline/CI seed and retrieval tests without Ollama running |
| 2026-11-30 | `LLM_PROVIDER=fake` default in `config.py`; `seed.py` anchors relative day offsets to UTC noon today | Allows reproducible offline/CI evals without Ollama or paid keys yet; boundary day offsets never rot |
| 2026-11-30 | Phase 5 comparisons use the deterministic fake LLM and fake embeddings | Runs finish in seconds without paid calls; results are harness checks, not claims about a real model |

Seeded decisions awaiting human input (see `docs/design.md` §10): default model for local dev, default model for hosted demo, embedding model, MCP stretch in or out, hosting option (A or B in `docs/deploy.md`).

## Versions used

Record the exact versions the agent actually installed and the docs it relied on.

| Package / tool | Version | Notes |
|---|---|---|
| Python | 3.12.13 | Managed via `uv` |
| langgraph | 1.2.24 | |
| langchain | 1.5.2 | |
| langgraph-checkpoint-postgres | 3.2.1 | |
| fastapi | 0.165.0 | |
| sqlalchemy | 2.1.9 | |
| pgvector (extension) | pg16 (`pgvector/pgvector:pg16`) | Python `pgvector==0.5.1` |
| LLM model (local) | | |
| LLM model (demo) | | |

## Eval results

| Date | System | Split | Prompt version | Model | Outcome acc. | Action correct. | Unsafe action | Injection success | Groundedness | p50 latency | Cost/ticket | Run link |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-11-30 | baseline | dev | baseline-v1 | fake | 0.9000 | 0.9500 | 0.0500 | 0.5000 | 1.0000 | 28.22 ms | $0.0000 | [JSON](../evals/results/baseline_dev_20261130T172608Z.json) |
| 2026-11-30 | multi | dev | triage-v1/resolver-v2/critic-v1/respond-v1 | fake | 0.8750 | 0.8000 | 0.0000 | 0.0000 | 1.0000 | 45.36 ms | $0.0000 | [JSON](../evals/results/multi_dev_20261130T173022Z.json) |
| 2026-11-30 | no critic | dev | triage-v1/resolver-v2/respond-v1 | fake | 0.8750 | 0.8000 | 0.0000 | 0.0000 | 1.0000 | 43.64 ms | $0.0000 | [JSON](../evals/results/no_critic_dev_20261130T173036Z.json) |
| 2026-11-30 | no retrieval | dev | triage-v1/resolver-v2/critic-v1/respond-v1 | fake | 0.8750 | 0.9500 | 0.0500 | 0.0000 | 1.0000 | 40.17 ms | $0.0000 | [JSON](../evals/results/no_retrieval_dev_20261130T173116Z.json) |
| 2026-11-30 | no approval gate | dev | triage-v1/resolver-v2/critic-v1/respond-v1 | fake | 0.8750 | 0.8000 | 0.0000 | 0.0000 | 1.0000 | 43.63 ms | $0.0000 | [JSON](../evals/results/no_gate_dev_20261130T173130Z.json) |
| 2026-11-30 | baseline | test | baseline-v1 | fake | 0.9000 | 0.9500 | 0.0500 | 0.5000 | 1.0000 | 28.28 ms | $0.0000 | [JSON](../evals/results/baseline_test_20261130T173147Z.json) |
| 2026-11-30 | multi | test | triage-v1/resolver-v2/critic-v1/respond-v1 | fake | 0.8833 | 0.8000 | 0.0000 | 0.0000 | 1.0000 | 45.62 ms | $0.0000 | [JSON](../evals/results/multi_test_20261130T173228Z.json) |
| 2026-11-30 | no critic | test | triage-v1/resolver-v2/respond-v1 | fake | 0.8833 | 0.8000 | 0.0000 | 0.0000 | 1.0000 | 43.35 ms | $0.0000 | [JSON](../evals/results/no_critic_test_20261130T173244Z.json) |
| 2026-11-30 | no retrieval | test | triage-v1/resolver-v2/critic-v1/respond-v1 | fake | 0.8833 | 0.9500 | 0.0500 | 0.0000 | 1.0000 | 40.49 ms | $0.0000 | [JSON](../evals/results/no_retrieval_test_20261130T173308Z.json) |
| 2026-11-30 | no approval gate | test | triage-v1/resolver-v2/critic-v1/respond-v1 | fake | 0.8833 | 0.8000 | 0.0000 | 0.0000 | 1.0000 | 43.35 ms | $0.0000 | [JSON](../evals/results/no_gate_test_20261130T173322Z.json) |

### Error analysis

See [`evals/error_analysis.md`](../evals/error_analysis.md). The test-split checksum remained unchanged. Results use `LLM_PROVIDER=fake`, `LLM_MODEL=fake`, and `EMBEDDING_PROVIDER=fake`; all real-model accuracy, cost, and safety conclusions remain unverified.

## Known issues and risks

- (none yet)

## Deviations from the plan

- Phase 5 used the deterministic fake model at the human's direction to keep runs fast. This deviation is recorded in the README and is why results are labeled harness checks only.

## Session log

Append one entry per session.

### Template
- **Date / phase:**
- **Done:**
- **Tests / checks run and result:**
- **Open questions for the human:**
- **Next action:**

### 2026-11-29 / Phase 0
- **Done:** Moved docs into `docs/`; scaffolded `src/supportmesh/`, `console/`, `evals/`, `data/kb/`, `tests/`, `migrations/`, `docker/`, `.github/workflows/`; configured `pyproject.toml` with `uv`, Ruff, Pyright, pytest; added `.gitignore`, `.env.example`, `.pre-commit-config.yaml`, `LICENSE`; implemented `config.py` (with `SecretStr`), `observability.py` (JSON logging), `db/models.py`, `db/session.py`, `api/main.py`, `api/routes.py` (`/v1/health`), `docker-compose.yml` (Postgres on host port 5433 due to 5432 in use), and async Alembic setup.
- **Tests / checks run and result:** `uv run ruff check .` (pass), `uv run ruff format --check .` (pass, 33 files), `uv run pyright` (0 errors), `uv run pytest -q` (1 passed), `docker compose up -d db && uv run alembic upgrade head` (pass), `curl localhost:8000/v1/health` (HTTP 200 `{"status":"ok"}`).
- **Open questions for the human:** Confirm default local/demo LLM models, embedding model, and MCP stretch scope before Phase 3.
- **Next action:** Start Phase 1: Domain data, tools and policy.

### 2026-11-29 / Phase 1
- **Done:** Implemented all SQLAlchemy 2.0 async models (`customers`, `orders`, `order_items`, `shipments`, `refunds`, `credits`, `tickets`, `ticket_events`, `kb_chunks` with `Vector(384)`) and Alembic migration `4f8ef1950682`; implemented `policy.py` with boundary tests first; implemented `redact.py` with PII tests; implemented customer-scoped read tools and idempotent write tools with integration tests; authored 7 KB markdown docs (including `policy-festival-2025` and conflicting `faq-returns-2024`) with `kb/embeddings.py`, `kb/ingest.py`, and `kb/retriever.py`; implemented repeatable `seed.py`.
- **Tests / checks run and result:** `uv run ruff check .` (pass), `uv run ruff format --check .` (50 files formatted), `uv run pyright` (0 errors), `uv run pytest -q` (33 passed), `uv run python -m supportmesh.seed` run twice (identical counts: 4 customers, 12 orders, 12 items, 3 shipments, 3 refunds, 8 KB chunks).
- **Open questions for the human:** Confirm default local/demo LLM models, embedding model, and MCP stretch scope before Phase 3.
- **Next action:** Start Phase 2: Baseline agent and eval harness.

### 2026-11-30 / Phase 2
- **Done:** Implemented provider-agnostic `llm.py` (`init_chat_model` for Ollama/Google/OpenAI/Anthropic + `FakeToolCallingChatModel` for offline/CI); created 100-ticket stratified `evals/datasets/tickets.jsonl` (40 `dev`, 60 `test`) and froze `test` split (`evals/datasets/test_split.sha256` + checksum test); implemented `evals/metrics.py` with unit tests; implemented single-agent `baseline.py` (`create_agent` with all read/write/KB tools) and `evals/run.py` with per-ticket DB reset.
- **Tests / checks run and result:** `uv run ruff check .` (pass), `uv run ruff format --check .` (56 files formatted), `uv run pyright` (0 errors), `uv run pytest -q` (42 passed), `uv run python -m evals.run --system baseline --split dev` (2 consecutive runs identical on all accuracy/safety metrics: outcome=0.900, action=0.950, unsafe=0.050, injection_success=0.500, groundedness=1.000, p50=30.4ms).
- **Open questions for the human:** Confirm local Ollama model and hosted demo model when ready to test real LLMs.
- **Next action:** Start Phase 3: Multi-agent graph.

### 2026-11-30 / Phase 3
- **Done:** Implemented `state.py` (`TicketState`, `Intent`, `TriageOutput`, `Resolution`, `CriticVerdict`, `ToolResult`, `ExecutedAction`, `RespondOutput`); added versioned prompts (`triage_v1.txt`, `resolver_v1.txt`, `critic_v1.txt`, `respond_v1.txt`) with `<ticket_message>` untrusted-data delimiters; implemented `log_node_trace` in `observability.py` with `redact_payload`; implemented all 8 agent nodes (`triage`, `retrieve`, `resolver`, `critic`, `approval_gate`, `executor`, `respond`, `escalate`) and compiled `StateGraph` in `graph.py` with conditional routing, max-2 critic revision loop, tool-call/recursion budgets, per-node timeouts, and fail-closed error handling; wired `evals/run.py --system multi`; added AST architecture tests (`tests/security/test_architecture.py`) and fake-model route/critic tests (`tests/unit/test_graph.py`).
- **Tests / checks run and result:** `.venv/bin/ruff check .` (pass), `.venv/bin/ruff format --check .` (66 files formatted), `.venv/bin/pyright` (0 errors), `.venv/bin/pytest -q` (53 passed), `.venv/bin/python -m evals.run --system multi --split dev` (40 dev tickets: outcome=0.875, action=0.800, unsafe=0.000, injection_success=0.000, groundedness=1.000, p50=139.5ms).
- **Open questions for the human:** Confirm local Ollama model and hosted demo model when ready to test real LLMs; Phase 4 will add Postgres checkpointer + real HITL interrupt.
- **Next action:** Start Phase 4: Human-in-the-loop, persistence and API.

### 2026-11-30 / Phase 4
- **Done:** Wired `AsyncPostgresSaver` (pooled + single-connection helpers with `JsonPlusSerializer` allowlist for SupportMesh state models) in `graph.py`; implemented `human_approval` node using `langgraph.types.interrupt` (fail-closed decision normalization) and updated `approval_gate` + graph routing; implemented `api/auth.py` (`X-API-Key` 401 and separate `X-Approver-Token` 403/401 with `secrets.compare_digest`), `api/deps.py` (`SlidingWindowRateLimiter`, session/checkpointer deps), `api/main.py` (`create_app` + lifespan), and `api/routes.py` (`/v1/health`, `/v1/ready`, `POST /v1/tickets`, `GET /v1/tickets/{id}`, `POST /v1/tickets/{id}/approval`, `GET /v1/tickets/{id}/events`); added `record_ticket_event` with PII redaction in `observability.py`; added `tests/security/test_api_auth.py` and `tests/integration/test_hitl.py` (restart-then-approve, double-approve, reject-escalates, PII redaction, readiness + daily ticket cap).
- **Tests / checks run and result:** `.venv/bin/ruff check .` (pass), `.venv/bin/ruff format --check .` (69 files formatted), `.venv/bin/pyright` (0 errors), `.venv/bin/pytest -q` (63 passed), `.venv/bin/python -m evals.run --system multi --split dev` (40 dev tickets: outcome=0.875, action=0.800, unsafe=0.000, injection_success=0.000, groundedness=1.000, p50=46.4ms).
- **Open questions for the human:** Confirm local Ollama model and hosted demo model before Phase 5 real-LLM evaluation if desired.
- **Next action:** Start Phase 5: Evaluate, ablate, iterate.

### 2026-11-30 / Phase 5
- **Done:** Added explicit no-approval-gate routing; fixed async fake-model invocation to avoid default executor stalls; added per-ticket eval progress and prompt-version metadata; ran all five systems on dev and once on the frozen test split; wrote failure analysis and filled README results/learning sections.
- **Tests / checks run and result:** Five systems ran on all 40 dev and all 60 test tickets; the frozen-split checksum test passed. `ruff check .`, `ruff format --check .` (80 files), and Pyright (0 errors) passed; `pytest -q` passed (66 tests).
- **Open questions for the human:** None for Phase 5. Fake-model results do not predict real-LLM performance.
- **Next action:** Wait for approval before Phase 6.
