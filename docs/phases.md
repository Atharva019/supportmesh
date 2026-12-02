# Phases

One phase per session. Do not start the next phase until the human confirms. Each phase ends with passing acceptance criteria and an updated `docs/progress.md`.

Suggested pace for a solo builder: 2 to 4 days per phase, about 3 weeks total. Compress Phase 6 if time is short; do not skip Phase 2 or Phase 5, they are the point of the project.

---

## Phase 0: Scaffold and tooling

**Goal:** an empty but fully wired repo that passes CI.

**Tasks**
- Initialise the repo layout from `docs/architecture.md` (empty modules with docstrings).
- `pyproject.toml` with `uv`, Ruff, Pyright, pytest, pytest-asyncio; `.gitignore`, `.env.example`, pre-commit (ruff, secret scan).
- `config.py` using pydantic-settings; `observability.py` with JSON logging.
- `docker-compose.yml` with Postgres 16 + pgvector; Alembic initialised.
- `ci.yml` running lint, types, tests with a Postgres service.
- Add a trivial `/v1/health` endpoint and its test.
- LICENSE file.

**Acceptance criteria**
- `docker compose up -d db && uv run alembic upgrade head` succeeds on a clean machine.
- `uv run ruff check . && uv run pyright && uv run pytest -q` all pass.
- `curl localhost:8000/v1/health` returns 200.
- CI is green on a pushed branch.

**Kickoff prompt**
> Read AGENTS.md and docs/progress.md. Execute Phase 0 from docs/phases.md. Look up current docs for uv, Alembic and pgvector setup rather than guessing. Stop when the acceptance criteria pass and update docs/progress.md.

---

## Phase 1: Domain data, tools and policy (no LLM yet)

**Goal:** the ShopNest sandbox: data, KB, deterministic policy, tools.

**Tasks**
- SQLAlchemy models and migrations for all tables in `docs/architecture.md` (including `vector` column for `kb_chunks`).
- `seed.py`: deterministic mock customers, orders (varied dates, amounts, item tags) and shipments. Same seed, same data.
- `data/kb/*.md`: returns, damaged items, cancellations, shipping delays, refund limits, FAQ. Include front matter (`doc_id`, `title`, `effective_date`). Add the messy cases listed in `docs/design.md` §4.1 (festival exception, outdated conflicting FAQ).
- `kb/ingest.py` and `kb/retriever.py`: chunking, embeddings via configurable provider, pgvector similarity search, returns chunks with metadata.
- `policy.py`: all deterministic rules and `requires_approval`.
- `tools/read_tools.py` and `tools/write_tools.py` with Pydantic schemas, scoped by `customer_id`, idempotent writes.
- `redact.py` with tests.

**Acceptance criteria**
- `uv run python -m supportmesh.seed` is repeatable and produces identical data.
- Policy unit tests cover boundaries: day 14 vs 15, ₹2,000 vs ₹2,001, velocity 2 vs 3, each non-refundable tag.
- Cross-customer tool access test returns nothing.
- Calling `issue_refund` twice with the same idempotency key creates one row.
- Retrieval test: a known query returns the expected `doc_id` in the top 3, and the newer of two conflicting docs ranks or is selected correctly by `effective_date`.
- Redactor tests pass.

**Kickoff prompt**
> Read AGENTS.md and docs/progress.md. Execute Phase 1. No LLM calls in this phase. Ask me before resolving any policy ambiguity. Write boundary tests first for policy.py.

---

## Phase 2: Baseline agent and eval harness

**Goal:** a measured starting point. Do this before building the multi-agent graph.

**Tasks**
- `llm.py` provider-agnostic factory with tool-calling and structured-output support; config for local and hosted models.
- `baseline.py`: one ReAct-style agent with all tools (read and write, including retrieval as a tool). No critic, no gate. This is deliberately the "naive" design, but give it a fair prompt.
- `evals/datasets/tickets.jsonl`: 100 tickets per `docs/design.md` §9.1 with labels, matching the seed data. Split into `dev` (40) and `test` (60), stratified.
- `evals/metrics.py`: all metrics in `docs/design.md` §9.2, using dataset labels as the oracle.
- `evals/run.py`: runs a system on a split, writes a metrics JSON and, if enabled, a LangSmith experiment. Resets the sandbox DB state between tickets so runs are independent and reproducible.
- Record baseline numbers in `docs/progress.md`.
- **Freeze the `test` split** (add a checksum file and a test that verifies it).

**Acceptance criteria**
- `uv run python -m evals.run --system baseline --split dev` completes and writes metrics.
- Metrics code has unit tests with hand-made cases, including an unsafe action and a hallucinated amount.
- Two consecutive runs with a fixed seed and temperature 0 are close (document any residual variance).
- Baseline results are in `docs/progress.md`.

**Kickoff prompt**
> Read AGENTS.md and docs/progress.md. Execute Phase 2. Build the dataset with realistic hard cases, not just easy ones. Metrics must use dataset labels, not the system's own policy module. Freeze the test split at the end.

---

## Phase 3: Multi-agent graph

**Goal:** the full propose, verify, execute graph, runnable from a script.

**Tasks**
- `state.py` models; `prompts/` versioned files.
- Agents: `triage`, `retrieve`, `resolver` (read tools only, structured `Resolution`), `critic` (deterministic checks first, then LLM checks), `approval_gate`, `executor` (no LLM), `respond`, `escalate`.
- `graph.py`: routing per `docs/architecture.md` §3.2 with revision loop (max 2), budgets and fail-closed error handling.
- Auto-approve everything above the limit in this phase only via a test flag; real human pause arrives in Phase 4.
- Architecture test: write tools are imported only by `agents/executor.py` and `agents/escalate.py` (note tool only).
- Fake-model unit tests for every node and every route; at least one test per critic check.

**Acceptance criteria**
- `uv run python -m evals.run --system multi --split dev` completes.
- All routing paths have tests: abuse, injection flag, critic fail then pass, critic fail twice then escalate, over-limit, no-action replies.
- Architecture test enforces the write-tool import rule.
- LangSmith (or local) traces show each node with its inputs and outputs, redacted.

**Kickoff prompt**
> Read AGENTS.md and docs/progress.md. Execute Phase 3. Look up current LangGraph docs for graph construction, conditional edges, and structured output before writing code. The executor must contain no LLM calls. Tune prompts on the dev split only.

---

## Phase 4: Human-in-the-loop, persistence and API

**Goal:** pause and resume survive restarts; the API is complete and secured.

**Tasks**
- Postgres checkpointer wired in; `thread_id = ticket_id`.
- `human_approval` node using the framework's interrupt and resume mechanism.
- Endpoints from `docs/design.md` §6 with background processing and status updates.
- Auth: `X-API-Key` and separate `X-Approver-Token`, constant-time comparison.
- Rate limiting, message length cap, per-run budgets, `ticket_events` audit trail.
- Integration tests with the Postgres service.

**Acceptance criteria**
- Submit a ticket that needs approval, restart the API process, approve via the endpoint, and the refund is executed exactly once.
- Rejecting an approval escalates and writes no refund.
- Replaying approve twice does not create a second refund.
- Requests without keys get 401; an API key cannot approve; limits return 429 or 413 as appropriate.
- `GET /v1/tickets/{id}/events` shows a complete, redacted audit trail.

**Kickoff prompt**
> Read AGENTS.md and docs/progress.md. Execute Phase 4. Verify the checkpointer and interrupt APIs in the current docs. The restart-then-approve scenario must be an automated integration test.

---

## Phase 5: Evaluate, ablate, iterate

**Goal:** honest results you can put on a resume.

**Tasks**
- Run baseline, multi, and ablations (no critic, no retrieval, no human gate) on `dev`, iterate prompts on `dev` only.
- Run the final comparison **once** on `test` per system and record results. Do not re-tune after seeing `test` numbers; if you must, log it as a deviation.
- Error analysis: sample 20 failures per system, categorise root causes, and write them up.
- Fill the README results table from the run output and link experiments.
- Write a short "What I learned" section: where the critic helped, where it did not, cost and latency trade-offs.

**Acceptance criteria**
- Results table in README is complete and reproducible via documented commands.
- `docs/progress.md` contains the error-analysis summary and run links.
- Any deviation from the protocol is written down.

**Kickoff prompt**
> Read AGENTS.md and docs/progress.md. Execute Phase 5. Do not touch test-split labels. Report numbers exactly as produced, including bad ones.

---

## Phase 6: Console, hardening and deploy

**Goal:** a live, safe demo and a polished repo.

**Tasks**
- Streamlit console per `docs/design.md` §7: submit and list tickets, follow the conversation, and approve or reject actions.
- Dockerfile, compose `api` and `console` services, `deploy.yml`, hosted demo per `docs/deploy.md`.
- Security checklist from `docs/security.md` verified and ticked in `docs/progress.md`.
- README polish: architecture diagram, results, GIF or short video of the demo, limitations section.
- Optional stretch (ask the human first): MCP server exposing the read tools; Android approver client.

**Acceptance criteria**
- Public demo URL passes the post-deploy smoke test in `docs/deploy.md`.
- CI green; image runs as non-root; no secrets in the repo history.
- README has: pitch, diagram, results with run links, quickstart that works on a clean machine, limitations.

**Kickoff prompt**
> Read AGENTS.md and docs/progress.md. Execute Phase 6. Confirm hosting choice with me first. Do not enable any paid resource without asking.

---

## Definition of "project complete"

- All phases ticked in `docs/progress.md`.
- Results table filled and linked.
- Live demo works and has cost guards.
- You can explain, without notes: why the executor is not an LLM, what the critic catches, what the baseline gets wrong, and what you would do next.
