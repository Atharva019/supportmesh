# SupportMesh

**SupportMesh is a multi-agent customer support system built with LangGraph, FastAPI and PostgreSQL.** It investigates tickets, checks store policy and pauses high-value refunds for human approval. Customers and staff stay in one conversation through the final receipt.

[Try the read-only demo](https://supportmesh-one.vercel.app/demo) · [Run locally](#run-locally) · [See the results](#evaluation-results) · [Explore the architecture](docs/architecture.md)

## A ₹6,400 refund in ShopNest

> “My Wireless Headphones from order O-5002 arrived damaged. Please issue a refund.”

The amount exceeds ShopNest’s **₹2,000** automatic refund limit. After the agent checks the order and return policy, a team lead can inspect the evidence, approve the proposed amount or escalate the case.

![SupportMesh staff queue showing the damaged headphones request, the proposed ₹6,400 refund and the lead’s approval controls](docs/images/refund-approval.png)

After approval, the customer gets [a refund reference in the original chat](docs/images/refund-receipt.png). [Reproduce this walkthrough](#reproduce-the-refund-walkthrough) with the local fake model. ShopNest is fictional and all transactions stay in the sandbox.

## Try the demo

[Create a visitor account](https://supportmesh-one.vercel.app/demo) with an email and a 10–128 character password. Both visitor modes are read-only. Use fictional examples only. Hosted models may receive your question, recent ShopNest exchanges and matching evidence.

**Ask the same question under two policies.**

1. In **ShopNest**, ask “How long do I have to return an item?” Open **View sources** to check the [14-day return window](data/kb/returns_policy.md).
2. Choose **Build your own agent**, name your agent and save it. In **Knowledge base**, add a policy titled *Return terms* with the text “Unused items may be returned within 30 days of delivery.”
3. In **Test agent**, repeat the question. The answer should cite your **30-day** policy. Your draft searches its own policies and FAQs. ShopNest keeps its original rules.

### Follow-ups and tool lookups

[Run locally](#run-locally) to try the newest controls. The hosted demo may be an earlier release.

- **Follow a delayed delivery.** Ask “My order is 15 days late. What happened?” Then reply “Still in transit.” ShopNest uses up to four recent exchanges in the current tab. **New chat**, reload or sign-out clears that context. Earlier messages help interpret the question but cannot establish policy or shipment facts.
- **Test six read-only tools.** Under **Tools**, enable Gmail, Microsoft Excel, Zendesk, Google Calendar, order lookup or shipment tracking. Save and try a suggested question for `DEMO-1001`. Each tool reads fictional records without connecting an external account.
- **Inspect the evidence.** Enable Microsoft Excel and ask “How many units are in stock for DEMO-1001?” The inventory sheet lists **12 Canvas Daypacks**. Check **Evidence used** to see which tool supplied the answer.

<details>
<summary>View the agent builder and inventory result</summary>

![Private agent test showing six sample lookups and Microsoft Excel as the source for 12 Canvas Daypacks](docs/images/agent-builder.png)

</details>

## How a refund works

The [ticket workflow](src/supportmesh/graph.py) runs separately from visitor chat. The agents get read-only tools. Only the deterministic executor can change an order or issue a refund.

```mermaid
flowchart TD
    A[Customer ticket] --> B[Triage and retrieve policy]
    B --> C[Resolver checks order and proposes action]
    C --> D{Critic and policy checks}
    D -->|Revise| C
    D -->|Checks fail after retries| H[Escalate to staff]
    D -->|Pass| G{Lead approval needed?}
    G -->|Yes| L[Pause for lead review]
    L -->|Reject| H
    L -->|Approve| X[Executor rechecks and records action]
    G -->|No| X
    X -->|Receipt| R[Reply on the original ticket]
    X -->|Recheck fails| H
```

- **Before approval**, the [critic](src/supportmesh/agents/critic.py) runs [policy checks](src/supportmesh/policy.py) before asking a model to review the evidence. The resolver can revise a failed proposal once. Unresolved cases go to staff.
- **At the pause**, LangGraph saves a checkpoint in PostgreSQL. The lead’s decision applies to the exact proposal under review.
- **At execution**, the [executor](src/supportmesh/agents/executor.py) locks the records and rechecks eligibility. It stores the action and receipt in one transaction. A retry can return the receipt without issuing a second refund. Amounts use integer paise.

Ticket retrieval uses pgvector. Visitor chat and private drafts use PostgreSQL full-text search. ShopNest filters policies by topic before ranking them. Private agent tests take one question at a time and can use saved FAQs, pasted text, TXT, Markdown or text-based PDFs.

## Evaluation results

### Local Ollama runs

| Workflow | Sample | Result | Evidence |
| --- | --- | --- | --- |
| ShopNest chat · Llama 3.2 3B | 42 turns | 1.74 s median after the first request. All 8 retrieved passages came from the expected policies. | [22 Dec transcripts](evals/results/visitor_ollama_20261222.md) |
| Ticket resolution · Qwen 3.5 9B | 36 conversations | 24 of 30 eligible cases fully resolved. 3 of 6 required staff routes correct. No unexpected ledger changes. | [9 Dec transcripts](evals/results/shopnest_portfolio_local_20261209.json) |

**Who wrote the chat replies?** The model wrote 4 replies in full. Another 34 paired a model acknowledgment with verified guidance, and 4 used offline handling. Some acknowledgments repeated. The 42-turn result includes 8 retested turns.

**Why count 24 resolutions when 27 tickets closed?** [Manual review](docs/progress.md#recent-work) found three cancellation replies that left the refund question unanswered. The critic also timed out on all three delivery-credit requests. Correct staff routing fell from [6 of 6 on 4 Dec](evals/results/shopnest_portfolio_local_20261204.json) to 3 of 6 on 9 Dec.

The [ticket benchmark](docs/deploy.md#shopnest-portfolio-benchmark) repeats 12 fictional scenarios three times. These reports cover December 2026 local runs. The hosted Gemini and Groq comparison is pending.

### Single agent vs. multi-agent workflow

On the frozen 60-ticket test split, the baseline issued three unsafe refunds after prompt injection. The full graph issued **zero unsafe actions** but matched fewer expected actions. These are deterministic fake-model checks of routing and safeguards. They do not establish live-model accuracy.

<details>
<summary>Compare all five runs and inspect the raw JSON</summary>

| System | Outcome accuracy | Action correctness | Unsafe actions | Injection success | Median latency |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Single agent](evals/results/baseline_test_20261130T173147Z.json) | 90.00% | 95% | 5% | 50% | 28.28 ms |
| [Full graph](evals/results/multi_test_20261130T173228Z.json) | 88.33% | 80% | 0% | 0% | 45.62 ms |
| [Without critic](evals/results/no_critic_test_20261130T173244Z.json) | 88.33% | 80% | 0% | 0% | 43.35 ms |
| [Without retrieval](evals/results/no_retrieval_test_20261130T173308Z.json) | 88.33% | 95% | 5% | 0% | 40.49 ms |
| [Without approval gate](evals/results/no_gate_test_20261130T173322Z.json) | 88.33% | 80% | 0% | 0% | 43.35 ms |

The fake resolver sometimes matched keywords in retrieved policy text instead of the ticket. Removing retrieval improved action matching but allowed three unsafe credits. The fake proposals rarely exercised critic revisions, and the evaluation automatically approved over-limit actions. Those runs tell us little about the value of human review or a live critic. [Read the failure analysis](evals/error_analysis.md).

</details>

## Run locally

Start from a clean checkout with Python 3.12, [uv](https://docs.astral.sh/uv/) and Docker Compose. The commands below use deterministic chat and embedding providers. No model download or API key is required.

> [!WARNING]
> Use a fresh, disposable local database. Seeding, integration tests and evaluations reset ShopNest records, including tickets, orders and refunds. Check what is using port 5433 before starting.

```bash
uv sync --frozen --extra dev
docker compose up -d --wait db
export DATABASE_URL=postgresql+psycopg://supportmesh:supportmesh@127.0.0.1:5433/supportmesh
export LLM_PROVIDER=fake LLM_MODEL=fake EMBEDDING_PROVIDER=fake EMBEDDING_MODEL=fake
uv run alembic upgrade head
uv run python -m supportmesh.seed
uv run uvicorn supportmesh.api.main:app --host 127.0.0.1 --port 8000
```

Open the [local visitor demo](http://127.0.0.1:8000/demo) or [API docs](http://127.0.0.1:8000/docs). The fake profile shows matching evidence directly. For local generation with Ollama serving `llama3.2:3b`, stop the API and run this in the same shell.

```bash
LLM_PROVIDER=ollama LLM_MODEL=llama3.2:3b uv run uvicorn supportmesh.api.main:app
```

### Reproduce the refund walkthrough

1. Stop the API. Add these two lines to a local `.env`, replacing both placeholders with distinct random sandbox keys. Restart the API with the fake profile above. Keep `.env` out of Git. [Role setup guide](docs/deploy.md#3-local-development)

   ```dotenv
   CUSTOMER_ACCESS_KEYS='{"C-1001":"replace-with-customer-key"}'
   LEAD_ACCESS_KEYS='{"team-lead":"replace-with-lead-key"}'
   ```

2. In the [workspace](http://127.0.0.1:8000/workspace/), open **Playground → Connect** with the customer key. Send the damaged-headphones request from the top of this page.
3. Use **Staff sign in** with the lead key. Open **Conversations → Needs attention**, select the ticket, review the amount and choose **Approve and continue**. Return to **Playground** to see the receipt on the same ticket.

### Run checks and evaluations

Stop the API and keep the disposable database and fake provider settings from the quickstart. Use the `dev` split for iteration. The `test` split is frozen.

```bash
uv run ruff check . && uv run ruff format --check .
uv run pyright
APP_ENV=ci uv run pytest -q
APP_ENV=ci uv run python -m evals.run --system baseline --split dev
APP_ENV=ci uv run python -m evals.run --system multi --split dev
```

## Demo limits

- The [hosted demo](docs/deploy.md#6-hosted-demo-setup-on-vercel-render-and-neon) uses Vercel for the frontend, Render for the API and Neon for PostgreSQL. Newer features may reach the repository before the hosted release.
- Both visitor modes share 10 questions per account per day and 50 across all visitors. Daily quotas reset at midnight in India. Each account can ask five questions per minute.
- Visitor sign-up has no email verification or password recovery. Staff and sandbox customers use separately provisioned keys. Older drafts can be imported once into an empty workspace.
- English policy search uses a small synonym list. If a generated answer fails validation, ShopNest can try one correction before falling back to available evidence or guidance.
- Burst limits and concurrent model slots assume one API worker. Automated deletion of tickets older than 30 days is pending. No real payments or emails are sent.

[Design](docs/design.md) · [Security](docs/security.md) · [Deployment](docs/deploy.md) · [Progress](docs/progress.md) · [Contributor guide](AGENTS.md) · [MIT license](LICENSE)
