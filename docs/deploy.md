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
| `DATABASE_URL` | `postgresql+psycopg://user:pass@host:5432/supportmesh` | yes | |
| `LLM_PROVIDER` | `ollama`, `google_genai`, `openai`, `anthropic` | yes | |
| `LLM_MODEL` | provider-specific | yes | Must support tool calling and structured output |
| `TRIAGE_MODEL` | falls back to `LLM_MODEL` | no | Cheaper model for triage |
| `EMBEDDING_PROVIDER` / `EMBEDDING_MODEL` | | yes | Vector dimension must match the migration |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | local only | |
| `LLM_API_KEY` | | demo | Provider key; use the provider's standard var name if the SDK requires it |
| `LANGSMITH_TRACING` | `true` / `false` | no | |
| `LANGSMITH_API_KEY` | | if tracing | |
| `LANGSMITH_PROJECT` | `supportmesh-dev` | no | Separate project per env |
| `API_KEYS` | comma-separated | yes | Client keys |
| `APPROVER_TOKEN` | long random string | yes | Separate from API keys |
| `AUTO_REFUND_LIMIT_PAISE` | `200000` | no | ₹2,000; policy default |
| `MAX_MESSAGE_CHARS` | `2000` | no | |
| `MAX_TOOL_CALLS_PER_RUN` | `6` | no | |
| `GRAPH_RECURSION_LIMIT` | `25` | no | |
| `RATE_LIMIT_PER_MIN` | `20` | no | Per API key |
| `DAILY_TICKET_CAP` | `200` | demo | Cost guard |

## 3. Local development

```bash
cp .env.example .env
docker compose up -d db
uv sync
uv run alembic upgrade head
uv run python -m supportmesh.seed
uv run uvicorn supportmesh.api.main:app --reload --port 8000
uv run streamlit run console/app.py
```

`docker-compose.yml` should define at least: `db` (Postgres 16 image with pgvector), `api`, `console`. The `api` and `console` services are optional for day-to-day development but must work with `docker compose up`.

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
6. Dependency audit and secret scan.
7. Build the Docker image (no push on PRs).

`.github/workflows/evals-manual.yml` (manual dispatch): runs the eval harness on the `dev` split against a chosen provider, uploads the metrics JSON as an artifact. Never run paid evals automatically on every push.

`.github/workflows/deploy.yml` on tags or `main` after CI is green: builds and pushes the image or triggers the host's deploy hook.

## 6. Hosting (demo)

Pick one path and record the choice in `docs/progress.md`. Verify current free-tier limits before committing, as they change.

**Option A (simple, low cost):** Render web service from the Dockerfile, plus Neon (or Supabase) Postgres with the `vector` extension enabled. Streamlit console on Streamlit Community Cloud or a second Render service, pointed at the API URL.

**Option B (Google ecosystem):** Cloud Run for API and console, Cloud SQL for Postgres with pgvector or a managed external Postgres, Secret Manager for secrets. More setup and a higher cost floor.

Either way:

- Run `alembic upgrade head` as a release or pre-deploy step, not inside app startup.
- Run the seed and KB ingestion once per environment, and again only when `data/kb/` changes.
- Free tiers may sleep when idle. Document the cold-start delay in the README and make the console show a "waking the API" state.
- Set `DAILY_TICKET_CAP` and a provider-side spend limit for the LLM key.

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

Then open the console, approve a pending ticket, and confirm the refund row appears exactly once.

## 9. Rollback

- Redeploy the previous image tag.
- Migrations must be backward compatible for one release (add before remove) so a rollback does not need a schema rollback.
- If a bad prompt version is the problem, revert the prompt file; prompt versions are recorded on every trace.

## 10. Cost control

- Use a small model for triage, a stronger one for the resolver and critic only if evals justify it.
- Cap tokens per call and tool calls per run.
- Provider-side spend limit plus `DAILY_TICKET_CAP`.
- Track cost per ticket in evals; report it in the README.
