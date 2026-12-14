# Architecture

## 1. Principles

1. **Propose, verify, execute.** Agents propose actions. A critic verifies them. A deterministic executor performs them.
2. **Least privilege.** Each agent sees only the tools it needs. LLM agents have read-only tools.
3. **Fail closed.** Errors and uncertainty route to human escalation.
4. **Everything observable.** Every node is traced and every state transition is written to an audit table.
5. **Provider-agnostic.** The LLM and embedding model are configuration, not code.

## 2. Stack

| Layer | Choice | Notes |
|---|---|---|
| Language / tooling | Python 3.12, `uv`, Ruff, Pyright, pytest | |
| Orchestration | LangGraph + LangChain (`init_chat_model`) | Check current docs before use |
| API | FastAPI, Pydantic v2, uvicorn | |
| Data | Postgres 16 + `pgvector` | One database for app data, vectors and checkpoints |
| ORM / migrations | SQLAlchemy 2 (async), Alembic, psycopg 3 | |
| Checkpointing | `langgraph-checkpoint-postgres` | Enables pause and resume |
| LLM | Ollama locally; a hosted model for the demo | Must support tool calling and structured output |
| Embeddings | Local `bge-small` family or hosted | Configurable |
| Observability | LangSmith, JSON logs | |
| Visitor auth and documents | argon2-cffi, email-validator, pypdf | Browser sessions and bounded PDF extraction |
| Browser frontend | HTML, CSS, and JavaScript | Served by FastAPI |
| Packaging | Docker, docker compose, GitHub Actions | |

Pin exact versions in `uv.lock`. Add nothing outside this table without asking the human.

## 3. Graph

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
  G -->|needs human| H[[human approval interrupt]]
  H -->|approved| X
  H -->|rejected| E
  X --> F[respond]
  E --> F
  F --> Z((END))
```

### 3.1 Nodes

| Node | LLM? | Tools | Input | Output |
|---|---|---|---|---|
| `triage` | Yes (small/cheap OK) | none | message | `intent`, `urgency`, `sentiment`, `route` |
| `retrieve` | No (embedding only) | pgvector search | message + intent | `retrieved[]` (doc_id, text, effective_date, score) |
| `resolver` | Yes | read tools only | message, retrieved, critic feedback | `Resolution`: `proposed_actions[]`, `draft_reply`, `cited_doc_ids[]` |
| `critic` | Hybrid | none | all evidence + `Resolution` | `CriticVerdict`: `passed`, `reasons[]`, `checks{}` |
| `approval_gate` | No | none | proposed actions | `approval = not_needed or pending` using `policy.requires_approval` |
| `human_approval` | No | none | proposed actions | pauses with `interrupt`; resumes with approve or reject |
| `executor` | **No** | write tools | approved actions | `tool_results[]`; writes idempotent rows |
| `respond` | Light LLM or template | none | outcome + tool results | `final_reply` grounded in results |
| `escalate` | No | `add_ticket_note` | reason | sets outcome `escalated`, writes handoff summary |

### 3.2 Routing rules

- After `triage`: `other`, `account_issue`, abuse, or injection flag goes to `escalate`; everything else goes to `retrieve`.
- For a damaged-item ticket with no order ID, `resolver` ends the turn with a fixed clarification reply. Other resolver questions pass through the critic and carry no proposed actions. The API records the open question and queues the next customer turn on the same ticket and checkpoint thread.
- When a damaged-item follow-up provides a single order ID, `resolver` fetches the customer-scoped order and refund eligibility before asking the model for a resolution. An order that cannot be found on the account leads to another clarification.
- After `critic`: pass goes to `approval_gate`; fail with `revision_count < 2` goes back to `resolver` with the critic's reasons; otherwise `escalate`.
- After `approval_gate`: no write actions means straight to `respond`; actions under the limit go to `executor`; otherwise `human_approval`.
- Per-run limits: LangGraph recursion limit, max tool calls per resolver run, per-node timeout, max tokens. Exceeding any limit escalates.

### 3.3 Critic checks

Deterministic checks (in `policy.py`, run first):

1. Order exists and belongs to the ticket's customer.
2. Action type is allowed for the intent.
3. Refund amount is at most the order's refundable amount.
4. Return or damage window satisfied (date arithmetic, boundary-inclusive as per policy).
5. Item is refundable (not digital, `final_sale`, or gift card).
6. Refund velocity under the limit.
7. Idempotency key not already used.

LLM checks (only if deterministic checks pass):

8. Draft reply contains no order ids, amounts or dates absent from tool results.
9. Every policy claim cites a retrieved `doc_id`, and the cited doc supports it.
10. Tone is polite and does not promise anything outside the proposed actions.

## 4. State

```python
class TicketState(TypedDict):
    ticket_id: str
    customer_id: str
    message: str                         # untrusted
    intent: Intent | None
    urgency: Literal["low", "medium", "high"] | None
    sentiment: Literal["negative", "neutral", "positive"] | None
    injection_suspected: bool
    retrieved: list[RetrievedChunk]
    tool_results: list[ToolResult]       # read-tool evidence
    resolution: Resolution | None
    critic: CriticVerdict | None
    revision_count: int
    approval: Literal["not_needed", "pending", "approved", "rejected"]
    executed: list[ExecutedAction]
    final_reply: str | None
    outcome: Literal["resolved", "escalated"] | None
    error: str | None
```

This is the intended shape. Adjust field names if the current LangGraph docs suggest a better pattern, and record the change in `docs/progress.md`.

## 5. Tools

| Tool | Type | Used by | Notes |
|---|---|---|---|
| `lookup_order(order_id)` | read | resolver | Scoped to the ticket's customer |
| `get_customer_history(customer_id)` | read | resolver | Last 90 days of orders, refunds, tickets |
| `get_shipment_status(order_id)` | read | resolver | Mocked carrier data |
| `check_refund_eligibility(order_id)` | read | resolver | Thin wrapper over `policy.py`, advisory only |
| `issue_refund(order_id, amount_paise, reason, idempotency_key)` | **write** | executor | Unique key in DB |
| `issue_credit(customer_id, amount_paise, reason, idempotency_key)` | **write** | executor | |
| `cancel_order(order_id, idempotency_key)` | **write** | executor | |
| `add_ticket_note(ticket_id, note)` | **write** | escalate, executor | |

Tools are plain async Python functions with Pydantic argument and result models, registered per agent. Wrapping them in an MCP server is an optional stretch.

## 6. Data model

| Table | Key columns |
|---|---|
| `customers` | id, name, email (fake), created_at |
| `orders` | id, customer_id, status, placed_at, delivered_at, estimated_delivery_at, total_paise |
| `order_items` | id, order_id, sku, name, price_paise, tags (`final_sale`, `digital`, `gift_card`) |
| `refunds` | id, order_id, amount_paise, reason, **idempotency_key (unique)**, created_at |
| `credits` | id, customer_id, amount_paise, reason, idempotency_key (unique) |
| `tickets` | id, customer_id, message, status, intent, outcome, final_reply, created_at |
| `ticket_events` | id, ticket_id, node, event, payload_json (redacted), created_at |
| `kb_chunks` | id, doc_id, title, effective_date, chunk_text, embedding `vector(N)` |
| LangGraph checkpoint tables | created by the checkpointer library |

All timestamps are UTC. Money is integer paise.

## 7. Human-in-the-loop sequence

```mermaid
sequenceDiagram
  participant C as Client
  participant API as FastAPI
  participant G as LangGraph
  participant DB as Postgres
  participant H as Approver
  C->>API: POST /v1/tickets
  API-->>C: 202 queued
  API->>G: run (thread_id = ticket_id)
  G->>DB: checkpoint after each node
  G-->>API: interrupted, approval required
  API->>DB: status = pending_approval
  H->>API: POST /v1/tickets/{id}/approval
  API->>G: resume with decision (same thread_id)
  G->>DB: executor writes refund (idempotency key)
  G-->>API: completed
  API->>DB: status = resolved
```

Resume must work after an API restart; this is an acceptance criterion in Phase 4.

## 8. Repository layout

```
src/supportmesh/
├── config.py            # pydantic-settings, all env vars
├── llm.py               # model factory (provider-agnostic)
├── state.py             # TicketState + domain models
├── graph.py             # builds and compiles the graph
├── baseline.py          # single-agent comparison system
├── policy.py            # deterministic rules (source of truth for enforcement)
├── redact.py            # PII redaction for logs and traces
├── observability.py     # logging + LangSmith setup
├── seed.py              # deterministic mock data + KB ingestion
├── agents/              # triage, resolver, critic, executor, human_gate, respond, escalate
├── tools/               # read_tools.py, write_tools.py, schemas.py
├── kb/                  # ingest.py, retriever.py
├── prompts/             # versioned prompt files
├── db/                  # models.py, session.py
└── api/                 # main.py, routes.py, auth.py, deps.py, workspace/ assets
evals/                   # datasets/, run.py, metrics.py, judges.py
data/kb/                 # policy markdown with front matter (doc_id, effective_date)
migrations/
tests/                   # unit/, integration/, security/
docker/, docker-compose.yml
.github/workflows/       # ci.yml, evals-manual.yml, deploy.yml
```

## 9. Configuration (env)

All configuration is read through `config.py`. Names and defaults are listed in `docs/deploy.md`.

## 10. Error handling

- LLM calls: timeout, retry with exponential backoff (max 2), then fail closed.
- Structured output failure: one automatic repair attempt, then escalate.
- Tool errors: returned to the resolver as data (so it can adapt) up to the tool-call budget; executor errors abort and escalate.
- Every node catches exceptions at the graph boundary, records them in `ticket_events`, and sets `error`.

## 11. Observability

- LangSmith tracing with tags: `prompt_version`, `model`, `system` (`baseline` or `multi`), `ticket_category`.
- Redaction function applied to inputs and outputs before they leave the process (see `docs/security.md`).
- Structured logs include `ticket_id`, `node`, `latency_ms`, `tokens`.
- Eval runs create named LangSmith experiments, linked from `docs/progress.md`.

## 12. Decision records

| ID | Decision | Reason |
|---|---|---|
| ADR-1 | Propose, verify, execute with a non-LLM executor | Removes the biggest class of agent failures (unsafe actions) by construction |
| ADR-2 | Deterministic policy checks plus LLM critic | Rules should be exact; language checks need an LLM |
| ADR-3 | One Postgres for data, vectors and checkpoints | Fewer moving parts; simpler deploy |
| ADR-4 | Baseline and eval harness before the multi-agent graph | You cannot claim improvement without a measured starting point |
| ADR-5 | Provider-agnostic model config | Local development is free; the hosted demo can use any provider |

## Read-only visitor API

The authenticated visitor flow runs separately from ticket processing.

| Endpoint | Behavior |
|---|---|
| `POST /v1/auth/signup`, `/v1/auth/login` | Accept email and password, issue a server session |
| `POST /v1/auth/logout` | Revoke that session |
| `GET /v1/usage` | Account and shared allowance plus next reset |
| `POST /v1/demo/chat` | Answer a question using the current ShopNest KB and fictional DEMO-1001 |
| `GET /v1/drafts/current`, `PUT /v1/drafts/current` | Retrieve or save the signed-in owner's revision-checked draft |
| `POST /v1/drafts/claim` | Claim an unowned legacy draft by key once |
| `GET /v1/drafts/current/documents`, `POST /v1/drafts/current/documents` | List policies or index a raw TXT, Markdown or PDF body with percent-encoded `X-Document-Title` |
| `GET`, `PUT`, `DELETE /v1/drafts/current/documents/{id}` | View extracted text, replace or remove a policy |
| `POST /v1/drafts/current/test` | Answer from the private draft's policies, FAQs and enabled fictional lookups |

Both question endpoints accept a JSON `question` and return a reply, source
titles, citations with excerpts and optional page numbers, tools used and mode.
Search weights titles and text, applies stemming and selected synonyms, and
ranks passages with PostgreSQL full-text search. The visitor index is separate
from the ticket graph's pgvector embeddings. No public key-issuing endpoint
remains. Browser writes require `X-SupportMesh: 1`.
