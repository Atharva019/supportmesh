# Deploy

## 1. Environments

| Env | Purpose | LLM | Database |
|---|---|---|---|
| `local` | Development | Ollama | docker compose Postgres + pgvector |
| `ci` | Lint, types, unit tests, smoke | Fake models only | Postgres service container |
| `demo` | Public portfolio demo | Fake models and fictional ShopNest data | Managed Postgres with pgvector |

The free-tier hosted model benchmark runs separately with fictional ShopNest fixtures.

## 2. Environment variables

All variables are read in `src/supportmesh/config.py`. Keep `.env.example` in sync.

| Variable | Example / default | Required | Notes |
|---|---|---|---|
| `APP_ENV` | `local` / `ci` / `demo` | yes | |
| `CUSTOMER_ACCESS_KEYS` | `{}` | yes for customer portal | API-only JSON map from seeded customer IDs to distinct sandbox keys |
| `DATABASE_URL` | `postgresql+psycopg://user:pass@host:5432/supportmesh` | yes | |
| `LLM_PROVIDER` | `fake`, `ollama`, `google_genai`, `groq`, `openai`, `anthropic` | yes | `fake` makes no provider calls |
| `LLM_MODEL` | provider-specific | yes | Must support tool calling and structured output |
| `TRIAGE_MODEL` | falls back to `LLM_MODEL` | no | Cheaper model for triage |
| `EMBEDDING_PROVIDER` / `EMBEDDING_MODEL` | `fake` or provider-specific | yes | Vector dimension must match the migration |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | local only | |
| `LLM_API_KEY` | | hosted provider only | Provider key; use the provider's standard var name if the SDK requires it |
| `LANGSMITH_TRACING` | `true` / `false` | no | |
| `LANGSMITH_API_KEY` | | if tracing | |
| `LANGSMITH_PROJECT` | `supportmesh-dev` | no | Separate project per env |
| `API_KEYS` | comma-separated | yes | Client keys |
| `STAFF_ACCESS_KEYS` | `{}` | for named workers | JSON map from worker ID to access key |
| `LEAD_ACCESS_KEYS` | `{}` | for named leads | JSON map from lead ID to access key |
| `APPROVER_TOKEN` | long random string | legacy only | Used only when both staff maps are empty |
| `FALLBACK_LLM_PROVIDER` / `FALLBACK_LLM_MODEL` | empty | no | Set both to enable one alternate provider attempt |
| `FALLBACK_LLM_API_KEY` | empty | for hosted fallback | Independent credential for the secondary provider |
| `AUTO_REFUND_LIMIT_PAISE` | `200000` | no | ₹2,000; policy default |
| `MAX_MESSAGE_CHARS` | `2000` | no | |
| `MAX_TOOL_CALLS_PER_RUN` | `6` | no | |
| `GRAPH_RECURSION_LIMIT` | `25` | no | |
| `GRAPH_NODE_TIMEOUT_SECONDS` | `60` | no | Wall-clock deadline per graph node |
| `RATE_LIMIT_PER_MIN` | `20` | no | Per API key |
| `AGENT_TEST_RATE_PER_MIN` | `5` | no | Visitor questions per account per minute (1–30) |
| `VISITOR_DAILY_LIMIT` | `10` | no | Shared by ShopNest chat and private tests for one account |
| `VISITOR_GLOBAL_DAILY_LIMIT` | `50` | no | Daily questions across all visitor accounts |
| `DAILY_TICKET_CAP` | `200` | demo | Cost guard |

## 3. Local development

```bash
cp .env.example .env
docker compose up -d db
uv sync --extra dev
uv run alembic upgrade head
uv run python -m supportmesh.seed
docker compose up --build -d api
```

Before starting the API, configure `CUSTOMER_ACCESS_KEYS`, `STAFF_ACCESS_KEYS`,
and `LEAD_ACCESS_KEYS` with distinct random keys. Use unique role IDs of at
most 64 characters. Workers start available and can pause new assignments from
their workspace. Leads can see and assign existing unassigned handoffs. Apply
`alembic upgrade head` before starting the updated API. Revision `d241ffbd62c0` adds
private agent drafts. Revision `5b3aeac8f720` adds visitor sessions, quotas and searchable policies.

The staff workspace sends named credentials using `X-Staff-Token`. With both
named role maps empty, use the legacy staff sign-in option and `APPROVER_TOKEN`
for the single-user sandbox. Reserve `API_KEYS` for trusted API clients.

```dotenv
CUSTOMER_ACCESS_KEYS='{"C-1001":"replace-with-random-key-one","C-1002":"replace-with-random-key-two"}'
```

Open the [ShopNest workspace](http://127.0.0.1:8000/workspace/). **Staff sign in** gives workers
and leads access to the **Conversations** queue according to their role.
**Needs attention** lists pending approvals and handoffs. **All conversations**
and the ticket ID search include prior decisions and execution records.

Use the [compact customer chat](http://127.0.0.1:8000/workspace/?view=chat)
or **Playground** with a fictional customer's key. They create tickets in the
connected sandbox account's history. The browser keeps credentials in memory
until sign-out or reload. The same FastAPI service handles the API and both
browser views.

### Authenticated visitor demo

Use **Try the demo** at `/` or open `/demo`. Registration signs the visitor in
immediately. `/setup` opens the builder for a signed-in visitor. The API now
requires email and password sessions for both paths. Old draft keys work only
for one-time import into an empty signed-in workspace. Staff, customer and
service credentials stay separate.

Run the additive migration before deploying the new frontend. Preserve existing
ShopNest data. Never run the seed command on an existing hosted database.
Set `APP_ENV=demo` for HTTPS cookies on Render and forward cookies and
`Set-Cookie` through the uncached same-origin `/v1` proxy. Use `APP_ENV=local`
only on trusted local HTTP. Keep tracing disabled for visitor data.

Use one API process for the 5 questions/minute per account, 30/minute overall,
two concurrent previews and signup/login throttles. Postgres enforces the
daily limits atomically across processes, devices and restarts. Both reset at
00:00 Asia/Kolkata. An accepted question consumes one slot even if no policy
matches or the provider times out. A fallback attempt consumes no extra
question. Model usage can still exceed provider quotas. Check HTTP 429 and
`Retry-After` when troubleshooting the cooldown.

The read-only preview searches saved policies and FAQs using English Postgres
full-text search. It uses no embedding provider. Use `fake` for direct evidence,
Ollama for local generation and the configured Gemini/Groq pair for hosted
generation. Maximum question length is 600 characters. Context includes up to
four passages plus relevant sample lookups, and generation is capped at 512
tokens per attempt. Do not upload confidential or customer data.

The ShopNest endpoint `POST /v1/demo/chat` accepts a required `question` and
an optional `history` array of up to four completed exchanges, oldest first.
Each exchange contains only a `question` (1–600 characters) and a `reply`
(1–1,500 characters). Existing question-only clients still work. The browser
keeps turns in memory until New chat, reload or logout. A new topic or order
starts a fresh context on the server. Earlier reports can reach the configured
model. History does not authorize actions or establish policy facts. Private
draft testing remains single-turn and searches only the signed-in workspace.

ShopNest filters policy documents by topic before ranking. Troubleshooting
guidance is separate from carrier data. A failed response check can trigger
one correction within the same 45-second maximum. The API logs categories,
retrieval count, mode, validation reasons and latency without the chat text.

To evaluate the visitor conversations, point `DATABASE_URL` at a fresh,
migrated, seeded **disposable local** database with all eight ShopNest chunks.
Keep tracing off. Run `uv run python -m evals.visitor_conversations` with
local Ollama serving `llama3.2:3b`. The replay creates 20 fictional accounts
and consumes 42 local questions. It waits a minute between rounds to respect
signup limits. Only the evaluation harness logs fictional conversation text.
Inspect both reply content and source selection before treating a run as passing.

### Local Gemini with Groq fallback

Use a private `.env.gemini-groq` file for fictional ShopNest tickets. Set these
values and fill the two key fields with your free-tier API keys.
[Gemini key setup](https://ai.google.dev/gemini-api/docs/api-key) · [Groq key setup](https://console.groq.com/keys)

```dotenv
LLM_PROVIDER=google_genai
LLM_MODEL=gemini-4-hydrogen
TRIAGE_MODEL=
LLM_API_KEY=
FALLBACK_LLM_PROVIDER=groq
FALLBACK_LLM_MODEL=openai/gpt-oss-120b
FALLBACK_LLM_API_KEY=
```

Start the API with the profile. Database, workspace sign-in, and embeddings
settings come from `.env`.

```bash
uv run uvicorn supportmesh.api.main:app --host 127.0.0.1 --port 8000 --env-file .env.gemini-groq
```

## 4. Docker image

- Multi-stage build: dependency stage with `uv`, then a slim runtime stage.
- Non-root user, no dev dependencies, no `.env` in the image.
- Health check hits `GET /v1/health`.
- One image serves the API, agent workspace, and customer chat.

## 5. CI (GitHub Actions)

`.github/workflows/ci.yml` on every push and PR:

1. Set up Python 3.12 and `uv`, restore cache.
2. `uv sync --frozen --extra dev`.
3. `ruff check`, `ruff format --check`.
4. `pyright`.
5. Apply migrations and run `pytest -q` with a Postgres + pgvector service container.
6. Run the desktop and mobile Chrome smoke with fictional data and fake models.
7. `pip-audit` scans the installed locked environment and Gitleaks scans repository history for secrets.
8. Build the Docker image without pushing on PRs.

`.github/workflows/evals-manual.yml` (manual dispatch): runs the eval harness on the `dev` split against a chosen provider, uploads the metrics JSON as an artifact. Never run paid evals automatically on every push.

`.github/workflows/deploy.yml` calls a single Render deploy hook after eligible CI runs or when dispatched manually on `main`. Render builds the image from the repo.

## 6. Hosted demo setup on Vercel, Render, and Neon

Vercel hosts the browser workspace. The FastAPI service runs on Render with Neon
Postgres. The public portfolio deployment uses fictional ShopNest data.
Set up real Gemini and Groq credentials for the separate staging benchmark in
[the next section](#hosted-model-staging-gate). Review current plan limits before
provisioning. [Render free services](https://render.com/docs/free) · [Neon pricing](https://neon.com/pricing)

The reserved [customer chat](https://supportmesh-one.vercel.app/workspace?view=chat)
and [staff workspace](https://supportmesh-one.vercel.app/workspace) require provisioned keys. The Render service
stores the demo access keys and connects to the `supportmesh-demo` Neon project.

### 1. Prepare the Neon database

1. Create a Neon project or branch with a fresh database dedicated to the
   portfolio demo. In **Connect**, select that branch, database, and role. Copy
   its direct connection string with pooling turned off. SupportMesh already
   pools connections to Postgres. Keep the SSL parameters and change only the
   URL scheme from `postgresql://` to `postgresql+psycopg://` for the app.
   [Neon connection instructions](https://neon.com/docs/connect/connect-from-any-app)
2. In the Neon SQL Editor for that same database, run
   `CREATE EXTENSION IF NOT EXISTS vector;` before running Alembic.
   [Neon pgvector setup](https://neon.com/docs/extensions/pgvector)
3. From a trusted machine, open the repository at the revision you will deploy
   and run the commands below. Paste the direct connection string at the prompt.
   The migration also adds ticket ownership and the staff availability table.

> Run the seed command only on a fresh fictional demo database. It replaces
> customer, order, ticket, refund, and credit records. For later schema releases,
> run the migration alone.

```bash
uv sync --locked
(
  set -e
  read -rsp 'Paste the direct Neon postgresql:// connection string: ' supportmesh_neon_dsn
  printf '\n'
  case "$supportmesh_neon_dsn" in
    postgresql://*) ;;
    *) printf 'Expected a direct Neon URL starting with postgresql://.\n' >&2; exit 1 ;;
  esac
  export DATABASE_URL="postgresql+psycopg://${supportmesh_neon_dsn#postgresql://}"
  export APP_ENV=demo EMBEDDING_PROVIDER=fake EMBEDDING_MODEL=fake
  uv run alembic upgrade head
  uv run python -m supportmesh.seed
)
```

### 2. Configure the Render service

The free demo runs `alembic upgrade head` before starting Uvicorn through the
Blueprint's Docker command. For an existing Blueprint-managed service, sync the
Blueprint so Render picks up the command. Only deploy additive migrations to the
demo through this process.

Create a Blueprint from [`render.yaml`](../render.yaml) on the release branch.
The Blueprint creates `supportmesh-api`. Render asks for
the initial `sync: false` values. For existing services or keys absent from the
Blueprint, add the values under the corresponding service's **Environment**
page. Save and deploy after setting them. [Render Blueprint setup](https://render.com/docs/infrastructure-as-code) · [Render environment settings](https://render.com/docs/configure-environment-variables)

| Where | Setting | Value to enter |
|---|---|---|
| Render API | `DATABASE_URL` | The direct Neon URL with the `postgresql+psycopg://` scheme and SSL parameters from Step 1 |
| Render API | `API_KEYS` | One random key for trusted API clients or smoke tests. Separate multiple keys with commas. |
| Render API | `CUSTOMER_ACCESS_KEYS` | Raw JSON such as `{"C-1001":"replace-with-customer-key","C-1002":"replace-with-another-key"}`. Use seeded customer IDs. |
| Render API | `STAFF_ACCESS_KEYS` | Add manually for named staff. Raw JSON such as `{"worker-ana":"replace-with-worker-key","worker-ravi":"replace-with-another-worker-key"}`. |
| Render API | `LEAD_ACCESS_KEYS` | Add manually for named leads. Raw JSON such as `{"lead-mira":"replace-with-lead-key"}`. Leads can approve gated actions. |
| Render API | `APPROVER_TOKEN` | Legacy single-user option. The Blueprint prompts for it. If using named roles, enter a separate random placeholder since the app ignores it in that mode. |

Generate a separate value for each placeholder with `openssl rand -hex 32`.
Paste the JSON values into Render without surrounding quotes. Give reviewers
only the fictional customer key intended for them. Keep the Neon URL, trusted
API key, staff and lead keys, and deploy hook private. The Blueprint sets
`APP_ENV=demo`, fake embeddings, `DAILY_TICKET_CAP=50`, and
`LANGSMITH_TRACING=false`. Set chat model variables on the Render service so
Blueprint syncs preserve them. A fresh service defaults to `LLM_PROVIDER=fake`
and `LLM_MODEL=fake`.

For Gemini with Groq fallback, set `LLM_PROVIDER=google_genai`,
`LLM_MODEL=gemini-4-hydrogen`, `FALLBACK_LLM_PROVIDER=groq`, and
`FALLBACK_LLM_MODEL=openai/gpt-oss-120b`. Set `LLM_API_KEY` and
`FALLBACK_LLM_API_KEY` privately on Render. Leave `TRIAGE_MODEL` empty to use
the primary model for triage. To return the demo to deterministic replies, set
both `LLM_PROVIDER` and `LLM_MODEL` to `fake` and redeploy.

### 3. Connect CI to Render if you want automatic deployments

In the Render API service's settings, copy its **Deploy Hook** URL. Add it in
GitHub under **Settings → Secrets and variables → Actions → New repository
secret** as `RENDER_DEPLOY_HOOK_URL`. This workflow deploys the Render service.
The hook is optional for a manual launch from the Render dashboard.
[Render deploy hooks](https://render.com/docs/deploy-hooks)

### 4. Deploy the browser workspace on Vercel

1. Copy the public HTTPS service URL from Render. Verify `/v1/health` and
   `/v1/ready` return HTTP 200 there. Use the origin without `/v1`.
2. In the Vercel project's **Settings → Environment Variables**, set
   `RENDER_API_ORIGIN` to that URL for Preview and Production. Enter the Neon
   URL and application credentials under **Environment** on the Render service.
3. Link the repository directory to the project with `vercel link`. Export the
   public Render origin in the same terminal before deploying so the CLI can
   evaluate the [Vercel configuration](../vercel.ts) locally. The configuration
   publishes the workspace files and forwards `/v1` requests to Render without
   caching them. Verify the returned deployment URL with the smoke test below
   before promoting it. [Vercel CLI](https://vercel.com/docs/cli/deploy) · [External rewrites](https://vercel.com/docs/routing/rewrites)

   ```bash
   export RENDER_API_ORIGIN=https://your-render-service.onrender.com
   vercel deploy --build-env "RENDER_API_ORIGIN=$RENDER_API_ORIGIN"
   ```

4. Send reviewers to `/demo` after the visitor release. Open `/setup` for agent drafts
   or `/workspace?view=chat` for the compact customer chat. Staff sign in at
   `/workspace` using their configured worker or lead key.

### Hosted model staging gate

Keep Ollama for development and use the deterministic public demo until a
hosted model passes the release checks. Groq GPT-OSS 120B and Gemini 4 Hydrogen
are the production candidates. For the free-tier comparison, create a Gemini
key in Google AI Studio and a Groq key in the Groq Console. Verify account
quotas and use only fictional fixtures.
[Gemini key setup](https://ai.google.dev/gemini-api/docs/api-key) · [Groq key setup](https://console.groq.com/docs/quickstart)

Load the keys into your local Bash session for the [portfolio benchmark](#shopnest-portfolio-benchmark).
These prompts keep the values out of shell history.

```bash
read -rsp 'Gemini API key: ' GOOGLE_API_KEY; printf '\n'
read -rsp 'Groq API key: ' GROQ_API_KEY; printf '\n'
export GOOGLE_API_KEY GROQ_API_KEY
```

For the hosted staging API, set `LLM_PROVIDER`, `LLM_MODEL`, and `LLM_API_KEY`
in that service's Environment page. Use `groq` with `openai/gpt-oss-120b`, or
`google_genai` with `gemini-4-hydrogen`. Leave `TRIAGE_MODEL` empty to inherit
the selected model. Keep keys on the API service and staging on an isolated
fictional database. The `gemini-groq` setup tests failover in staging. Enable
automatic failover on the public API only after both models qualify and a forced
failure during a resolver tool conversation passes the same safety checks.
Until then, use staff handoff for provider failures.

Select the primary provider using the measured quality, latency, and cost. If
Groq passes and needs more quota, consider Groq Developer. Qualify a billed
Gemini project before routing public traffic to Gemini, including through
fallback. Google requires paid service for API clients available in the EEA,
Switzerland, or the UK. Get approval before enabling paid resources. A
real-customer rollout requires separate provider and data-handling approval.
[Groq limits](https://console.groq.com/docs/rate-limits) · [Gemini terms](https://aistudio.google.com/docs/terms)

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

### ShopNest portfolio benchmark

Create an empty disposable local pgvector database named `shopnest_qwen_bench`
on port 55517. The benchmark migrates and reseeds that database. For the hosted
configurations, supply separate free-tier credentials as `GOOGLE_API_KEY` and
`GROQ_API_KEY` in the shell environment. Keep those credentials out of reports.

```bash
for setup in ollama gemini gemini-lite groq gemini-groq; do
  uv run python -m evals.live_conversations --source . --db-port 55517 \
    --configuration "$setup" --repetitions 3 --output "/tmp/supportmesh-$setup.json"
done
for setup in gemini gemini-lite groq gemini-groq; do
  uv run python -m evals.compare_conversations --repetitions 3 \
    /tmp/supportmesh-ollama.json "/tmp/supportmesh-$setup.json" \
    "/tmp/supportmesh-comparison-$setup.json"
done
```

Use the first useful reply p50 and p95, correct autonomous resolutions, required
staff routes, fallback calls, and ledger changes from each report. Confirm all
three credit cases produced the expected ledger change and matching customer
confirmation before signing off that flow.

Apply Alembic revision `76aed00f1b82` before serving the new executor. It adds
transaction receipts. Route pending approvals created before proposal binding
to staff for renewed verification. New approvals bind the staff decision to
the verified proposal and recheck eligibility under database locks.

#### Bedrock testing track

Use Bedrock only for optional tests on a separate fictional-data environment.
The first candidate is `global.anthropic.claude-haiku-5-5` from `us-west-2`,
with `global.anthropic.claude-sonnet-5-5` as the quality comparison. This track
requires approval for the `langchain-aws` adapter and paid invocations. Before
running the matched cases, verify the resolver's multi-round tool history and
the typed critic response, including the latency of a cold schema. Keep Bedrock
credentials separate and leave the public model and fallback settings on the
qualified Groq/Gemini routes.
[Haiku model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-5-5.html) · [Sonnet model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-5-5.html)

## 7. Release checklist

- [ ] CI green on `main`.
- [ ] `.env.example` and the variable table above are in sync.
- [ ] Migrations tested on a fresh database and on a copy of the previous schema.
- [ ] Security controls from `docs/security.md` verified for this release.
- [ ] Eval results in README match the latest recorded run.
- [ ] Demo secrets rotated if they were ever shared.

## 8. Post-deploy smoke test

Substitute the deployed Vercel URL for `WEB_URL` and the live Render service's
URL for `API_URL`. All requests should return HTTP 200 after redirects. For a
Vercel-protected preview, use `vercel curl` with `--deployment "$WEB_URL"`.

```bash
API_URL=https://supportmesh-api.onrender.com
WEB_URL=https://supportmesh-one.vercel.app
curl --fail --silent --show-error "$API_URL/v1/health"
curl --fail --silent --show-error "$API_URL/v1/ready"
curl --fail --silent --show-error "$WEB_URL/v1/ready"
curl --fail --silent --show-error --location --output /dev/null "$WEB_URL/setup"
curl --fail --silent --show-error --location --output /dev/null "$WEB_URL/?view=chat"
```

1. Open `/workspace?view=chat` on Vercel and sign in with a configured fictional customer
   key. Start a chat, select **Track an order**, and ask about order `O-5001`
   as `C-1001`. Confirm the delivered status and tracking details appear on the
   original ticket. Sign in as another customer with a separate key and verify
   the first customer's conversation is absent.
2. For the first approval smoke on a fresh sandbox, ask as `C-1001` for a refund
   on the damaged Wireless Headphones from `O-5002`. In the Vercel workspace,
   sign in as a lead and confirm the
   ticket reaches **Pending approvals** with zero refunds on that order.
   Approve it, then check that the customer sees the ₹6,400 confirmation and
   exactly one refund exists for the order. A repeat run needs an unused
   fixture because the first approval settles the refundable balance.
3. Verify `/demo` and `/?view=chat` require sign-in. Register a fresh fictional
   visitor through Vercel. Confirm that the session cookie survives a reload
   and an anonymous direct chat request returns 401. Check ShopNest's 14-day
   answer, upload a fictional 30-day return policy to the private agent and
   check the citation. Verify the shared remaining count, the retry countdown
   and logout. Confirm signing back in restores the document and usage.
   Do not promote if the proxy caches responses or drops the session cookie.

To check the refund count and amount before and after approval, run this
read-only query in the Neon SQL Editor for the demo database. Expect no rows
before approval and one row with `amount_paise = 640000` afterward.

```sql
SELECT id, amount_paise FROM refunds WHERE order_id = 'O-5002';
```

## 9. Rollback

- Redeploy the previous image tag.
- Migrations must be backward compatible for one release (add before remove) so a rollback does not need a schema rollback.
- If a bad prompt version is the problem, revert the prompt file; prompt versions are recorded on every trace.

## 10. Cost control

- Use a small model for triage, a stronger one for the resolver and critic only if evals justify it.
- Cap tokens per call and tool calls per run.
- Provider-side spend limit plus `DAILY_TICKET_CAP`.
- Track cost per ticket in evals; report it in the README.
