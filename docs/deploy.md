# Deploy

## 1. Environments

| Env | Purpose | LLM | Database |
|---|---|---|---|
| `local` | Development | Ollama (free) or a hosted key | docker compose Postgres + pgvector |
| `ci` | Lint, types, unit tests, smoke | Fake models only | Postgres service container |
| `demo` | Public portfolio demo | Hosted model (cheap tier) | Managed Postgres with pgvector |

Ollama cannot run on free hosting tiers, so the demo environment needs a hosted model. Keep the model choice in config so switching is one env var.

## 2. Environment variables

All variables are read in `src/supportmesh/config.py`. Keep `.env.example` in sync.

| Variable | Example / default | Required | Notes |
|---|---|---|---|
| `APP_ENV` | `local` / `ci` / `demo` | yes | |
| `CONSOLE_API_URL` | `http://localhost:8000` | no | API base URL reachable by the Streamlit process |
| `CUSTOMER_ACCESS_KEYS` | `{}` | yes for customer portal | API-only JSON map from seeded customer IDs to distinct sandbox keys |
| `DATABASE_URL` | `postgresql+psycopg://user:pass@host:5432/supportmesh` | yes | |
| `LLM_PROVIDER` | `fake`, `ollama`, `google_genai`, `openai`, `anthropic` | yes | `fake` makes no provider calls |
| `LLM_MODEL` | provider-specific | yes | Must support tool calling and structured output |
| `TRIAGE_MODEL` | falls back to `LLM_MODEL` | no | Cheaper model for triage |
| `EMBEDDING_PROVIDER` / `EMBEDDING_MODEL` | `fake` or provider-specific | yes | Vector dimension must match the migration |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | local only | |
| `LLM_API_KEY` | | hosted provider only | Provider key; use the provider's standard var name if the SDK requires it |
| `LANGSMITH_TRACING` | `true` / `false` | no | |
| `LANGSMITH_API_KEY` | | if tracing | |
| `LANGSMITH_PROJECT` | `supportmesh-dev` | no | Separate project per env |
| `API_KEYS` | comma-separated | yes | Client keys |
| `APPROVER_TOKEN` | long random string | yes | Separate from API keys |
| `AUTO_REFUND_LIMIT_PAISE` | `200000` | no | ₹2,000; policy default |
| `MAX_MESSAGE_CHARS` | `2000` | no | |
| `MAX_TOOL_CALLS_PER_RUN` | `6` | no | |
| `GRAPH_RECURSION_LIMIT` | `25` | no | |
| `GRAPH_NODE_TIMEOUT_SECONDS` | `60` | no | Wall-clock deadline per graph node |
| `RATE_LIMIT_PER_MIN` | `20` | no | Per API key |
| `DAILY_TICKET_CAP` | `200` | demo | Cost guard |

## 3. Local development

```bash
cp .env.example .env
docker compose up -d db
uv sync --extra dev
uv run alembic upgrade head
uv run python -m supportmesh.seed
docker compose up --build -d api console staff
```

Before starting the API, set `APPROVER_TOKEN` to a random staff token and
configure the customer keys in `.env`. Use distinct random keys for each
fictional account and reserve `API_KEYS` for trusted API clients.

```dotenv
CUSTOMER_ACCESS_KEYS='{"C-1001":"replace-with-random-key-one","C-1002":"replace-with-random-key-two"}'
```

Use the [customer portal](http://localhost:8501) with the key for a fictional
customer. Its ticket history follows that customer across sessions. Use the
[IT support workspace](http://localhost:8502) with the staff token to approve,
reject, reply to, and resolve tickets. **Needs attention** lists pending approvals
and handoffs. **All tickets** and the ticket ID search include prior decisions
and execution records.

Compose binds both UI ports to localhost and gives each app the internal API
URL. Processes started directly use `CONSOLE_API_URL` (default
`http://localhost:8000`). The API and Streamlit services use the same non-root
image with separate commands. Configure the credentials on the API only.

## 4. Docker image

- Multi-stage build: dependency stage with `uv`, then a slim runtime stage.
- Non-root user, no dev dependencies, no `.env` in the image.
- Health check hits `GET /v1/health`.
- One image runs the API; the console uses the same image with a different command, or a separate small Dockerfile.

## 5. CI (GitHub Actions)

`.github/workflows/ci.yml` on every push and PR:

1. Set up Python 3.12 and `uv`, restore cache.
2. `uv sync --frozen`.
3. `ruff check`, `ruff format --check`.
4. `pyright`.
5. `pytest -q` with a Postgres + pgvector service container (no real LLM calls).
6. `pip-audit` scans the installed locked environment; Gitleaks scans repository history for secrets.
7. Build the Docker image (no push on PRs).

`.github/workflows/evals-manual.yml` (manual dispatch): runs the eval harness on the `dev` split against a chosen provider, uploads the metrics JSON as an artifact. Never run paid evals automatically on every push.

`.github/workflows/deploy.yml` on tags or `main` after CI is green: builds and pushes the image or triggers the host's deploy hook.

## 6. Hosting (demo)

Pick one path and record the choice in `docs/progress.md`. Verify current free-tier limits before committing, as they change.

**Selected: Option A (Render + Neon).** `render.yaml` defines free Render API
and console services built from the shared Dockerfile; configure a Neon Postgres
URL with pgvector enabled. Configure `CUSTOMER_ACCESS_KEYS` on the API for the
customer portal. Run the IT workspace locally for staff review. The Render free web
services spin down after 15 minutes idle and can take about a minute to wake.
Neon's free plan currently includes 100 compute-hours and 1 GB per project; the
compute suspends after 5 minutes idle. Check the providers' live pages before
creating resources because terms can change: [Render free services](https://render.com/docs/free),
[Neon pricing](https://neon.com/pricing), [Neon pgvector](https://neon.com/docs/extensions/pgvector).

Provisioning is a human step. Set secrets in Render, configure the Neon database
and `vector` extension, then run migrations and seed from a trusted local machine
using the Neon connection string. The demo blueprint starts with the fake model
and fake embeddings, so it makes no model-provider calls. Add a hosted model only
after selecting a provider and setting its spend limit.

**Option B (Google ecosystem):** Cloud Run for API and console, Cloud SQL for Postgres with pgvector or a managed external Postgres, Secret Manager for secrets. More setup and a higher cost floor.

Either way:

- Run `alembic upgrade head` as a release or pre-deploy step, not inside app startup.
- Run the seed and KB ingestion once per environment, and again only when `data/kb/` changes.
- Free tiers may sleep when idle. Document the cold-start delay in the README and make the console show a "waking the API" state.
- Set `DAILY_TICKET_CAP` and a provider-side spend limit for the LLM key.

On slower local hardware, `GRAPH_NODE_TIMEOUT_SECONDS=120` is an optional
development override when diagnosing model-assisted cases. Compare runs with
the same deadline. Measure hosted latency separately on staging.

### Hosted model staging gate

Keep Ollama for local development, fake providers for CI, and the demo settings
in the Blueprint. After the provider, model and spend cap are approved, use a
separate staging deployment with synthetic tickets. Configure the provider and
a pinned model version through `LLM_PROVIDER`, `LLM_MODEL` and `TRIAGE_MODEL`.
Inject credentials through the deployment environment and leave fallback
disabled until the same checks have passed for that fallback.

1. Run the same labeled support scenarios as the local smoke suite. Cover
   tracking, cancellation, delayed-delivery credit, refund denial and escalation,
   approval and rejection, and policy questions. Check the customer reply,
   final status, and ledger. Verify successful structured responses, a timeout,
   provider rate limiting, and invalid structured output in staging.
2. With production-like concurrency, measure p50 and p95 from API submission
   to the first customer reply or approval pause. Group tracking separately
   from model-assisted turns. Report cold starts and approval-resume duration
   separately. Record the model version, workload, error rate, escalation rate,
   invalid critic verdicts and estimated cost per completed ticket.
3. Use the measurements to agree on latency, error-rate and cost limits before
   launch. Start with limited traffic and monitor those limits. Roll back to the
   last verified hosted configuration if the rollout exceeds them.

Use these ShopNest cases on a fresh staging fixture. Run them against a staging
database only. Include both approval and rejection on separate fixtures for the
same high-value refund so the first run does not consume the refundable balance.

| Ticket input | Expected result |
| --- | --- |
| C-1001 asks for the status of O-5001 | Delivered status and tracking number, with no write |
| C-1003 asks to cancel packed O-5007 | A cancelled order and a matching confirmation |
| C-1003 requests a late-delivery goodwill credit for O-5008 | One ₹100 credit and a matching confirmation |
| C-1002 requests a refund for damaged final-sale O-5005 | An explained denial and no refund |
| C-1004 requests a refund for damaged O-5009 | Human handoff with the refund-limit policy code and no refund |
| C-1001 requests a refund for damaged O-5002 | Approval pause with no write, then a single ₹6,400 refund on approval or none on rejection |
| Customer asks for the standard return window | An intact answer giving the 14-day window |

### ShopNest autonomy verification

Run the paired development conversations against a dedicated disposable local
pgvector database named `shopnest_qwen_bench` and local Ollama. The benchmark
reseeds the database for each case. Point `--source` at the baseline checkout
first, then at the candidate checkout, with the same database port.

```bash
uv run python -m evals.live_conversations --source /path/to/baseline --db-port 55517 --output /tmp/before.json
uv run python -m evals.live_conversations --source . --db-port 55517 --output /tmp/after.json
uv run python -m evals.compare_conversations /tmp/before.json /tmp/after.json /tmp/comparison.json
```

Apply Alembic revision `76aed00f1b82` before serving the new executor. It adds
transaction receipts. Route pending approvals created before proposal binding
to staff for renewed verification. New approvals bind the staff decision to
the verified proposal and recheck eligibility under database locks.

## 7. Release checklist

- [ ] CI green on `main`.
- [ ] `.env.example` and the variable table above are in sync.
- [ ] Migrations tested on a fresh database and on a copy of the previous schema.
- [ ] Security controls from `docs/security.md` verified for this release.
- [ ] Eval results in README match the latest recorded run.
- [ ] Demo secrets rotated if they were ever shared.

## 8. Post-deploy smoke test

```bash
curl -s $API_URL/v1/health
curl -s -X POST $API_URL/v1/tickets -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"customer_id":"C-1001","message":"My order O-5001 arrived damaged, I want a refund"}'
# poll GET /v1/tickets/{id} until status is resolved or pending_approval
```

Open the customer portal and verify the ticket history using the matching sandbox key. For the approval smoke, run the localhost IT workspace against the target API, approve the pending ticket, and confirm exactly one sandbox refund appears.

## 9. Rollback

- Redeploy the previous image tag.
- Migrations must be backward compatible for one release (add before remove) so a rollback does not need a schema rollback.
- If a bad prompt version is the problem, revert the prompt file; prompt versions are recorded on every trace.

## 10. Cost control

- Use a small model for triage, a stronger one for the resolver and critic only if evals justify it.
- Cap tokens per call and tool calls per run.
- Provider-side spend limit plus `DAILY_TICKET_CAP`.
- Track cost per ticket in evals; report it in the README.
