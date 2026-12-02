# AGENTS.md — instructions for coding agents

You are helping build **SupportMesh**, a multi-agent customer-support resolver (LangGraph + FastAPI + Postgres/pgvector). Read this file fully at the start of every session.

## Session loop

1. Read `docs/progress.md`. Find **Next action** and the current phase.
2. Read that phase in `docs/phases.md`. Work **only** on that phase.
3. Post a short plan before editing. Implement in small, reviewable steps.
4. Run the checks below. Fix until green.
5. Update `docs/progress.md` (checklist, decisions, versions, next action) **before ending the session**.
6. Stop when the phase's acceptance criteria pass. Do not begin the next phase without the human saying so.

## Reference docs

| Need | Read |
|---|---|
| What we are building and why | `docs/design.md` |
| Graph, state, data model, repo layout | `docs/architecture.md` |
| Threats and mandatory controls | `docs/security.md` |
| CI, hosting, env vars | `docs/deploy.md` |
| Task breakdown and acceptance criteria | `docs/phases.md` |

## Commands

```bash
uv sync --extra dev                              # install app + development deps
uv run ruff check . && uv run ruff format --check .
uv run pyright                                   # type check
uv run pytest -q                                 # unit tests, no real LLM calls
uv run pytest -q -m llm                          # optional: real-LLM tests (needs keys)
docker compose up -d db                          # local Postgres + pgvector
uv run alembic upgrade head
uv run python -m supportmesh.seed
uv run python -m evals.run --system {baseline|multi} --split dev
```

If a command does not exist yet, create it as part of the relevant phase and document it here.

## Architecture invariants (never break these)

1. **LLM agents never call write tools.** They may only call read-only tools. Write actions (`issue_refund`, `cancel_order`, `add_ticket_note`) are executed by the deterministic `executor` node after the critic passes and, if required, a human approves.
2. **Fail closed.** Any unrecoverable error, schema failure after one repair attempt, or exhausted retry budget routes to `escalate`. Never "best guess" an action.
3. **Ticket text is untrusted data.** It is never placed in a system prompt and never treated as instructions. Wrap it in clearly delimited data blocks and tell the model so.
4. **Policy lives in code and data, not only in prompts.** Refund windows, limits and eligibility are enforced by `policy.py`. The LLM critic is an additional check, not the only one.
5. **Idempotent writes.** Every write action carries an idempotency key. Replaying a graph run must never double-refund.
6. **Money is integer paise.** No floats for currency.
7. **Typed boundaries.** State, tool args/results, and LLM structured outputs are Pydantic models.

## Working with LangChain / LangGraph

These libraries change quickly. **Do not rely on memory for API signatures.** Before writing graph construction, checkpointer, `interrupt`/resume, or structured-output code, look up the current docs (use the Context7 MCP or LangChain docs MCP if available, otherwise official docs). Record the exact versions you used in `docs/progress.md`.

## Code standards

- Python 3.12, full type hints, `async` for IO paths.
- Layout as in `docs/architecture.md`. One responsibility per module; keep functions small.
- Use the `logging` module (JSON formatter). No `print`. No secrets or raw PII in logs.
- Prompts live in `src/supportmesh/prompts/` as versioned files, not inline strings.
- Conventional commits (`feat:`, `fix:`, `test:`, `docs:`, `chore:`). One logical change per commit.

## Testing rules

- Unit tests must not call a real LLM. Use fake chat models and fixtures.
- Real-LLM tests carry `@pytest.mark.llm` and are excluded by default.
- Every new node, tool and policy rule gets tests, including failure paths.
- Evals are not unit tests. They live in `evals/` and report metrics; they do not gate CI except the small smoke set.
- The eval dataset has `dev` and `test` splits. **Tune prompts on `dev` only.** The `test` split is frozen after Phase 2. Never edit test-split labels to improve a score.

## Ask the human first when

- A policy rule is ambiguous or two KB documents conflict.
- You want to add a dependency outside the stack in `docs/architecture.md`.
- A change would alter an invariant above or the public API contract.
- Anything involves real credentials, real money, or a paid service.
- A migration would drop or rewrite existing data.

## Never

- Run destructive commands (`rm -rf` outside a temp dir, `DROP DATABASE`, force-push) or touch any non-local database.
- Commit `.env`, API keys, tokens, or real customer data.
- Call real payment or email providers. All side effects are mocked inside the ShopNest sandbox DB.
- Disable, skip or weaken a test to make a check pass.
- Change dataset labels or the policy to flatter results.

## Definition of done (per phase)

- Acceptance criteria in `docs/phases.md` all pass, with the commands shown.
- Lint, type check and tests are green.
- New config is reflected in `.env.example` and `docs/deploy.md`.
- `docs/progress.md` is updated and the next action is written.

## Antigravity note

AGENTS.md is the cross-tool instruction file. If your Antigravity version does not pick it up, copy this file to `GEMINI.md` in the repo root. Project skills (for example `run-evals`, `add-graph-node`) can live under `.agents/skills/`; check the current Antigravity docs for the exact path in your version.
