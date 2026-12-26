# Progress

> The coding agent updates this file at the end of **every** session. Keep entries short and factual. Do not delete history; append.

## Current status

- **Current phase:** 6 (in progress)
- **Last updated:** 2026-12-26
- **Current focus:** Hosted visitor demo verification and local workflow quality.
- **Hosted demo:** [SupportMesh on Vercel](https://supportmesh-one.vercel.app/) is live with [the free Render API](https://supportmesh-api.onrender.com/v1/health) and the isolated Neon demo database. Gemini 4 Hydrogen is the primary model and Groq GPT-OSS 120B is the fallback. Live chat smoke passed. The broader provider benchmark remains pending. AWS deployment is on hold.
- **Hosted agent setup:** [Visitor demo](https://supportmesh-one.vercel.app/demo) uses email and password sign-in and private policy search. Render is running revision `61ebe2e` with Gemini 4 Hydrogen primary and Groq GPT-OSS 120B fallback.

## Recent work

- 2026-12-26 — ShopNest and configured draft previews now greet visitors without a model call. Local Ollama `llama3.2:3b` retained DEMO-1001 across “Hello!” and “Any update?”. Two tracking turns produced one prompt cache miss and one hit. Chat responses used `private, no-store`. Draft settings and quotas survived sign-out and sign-in on disposable pgvector. Ruff, formatting, Pyright, 152 default tests and desktop/mobile Chrome passed. One live-model test was deselected. Package versions unchanged. Local only.

- 2026-12-24 — Refreshed the [README](../README.md) with local screenshots, the ₹6,400 approval walkthrough, visitor follow-ups, six sample tools and separate Ollama and fake-model results. Chrome verified the 14-day and 30-day policies, Excel evidence and the same-ticket refund receipt with fake providers on disposable pgvector. Ruff, formatting, Pyright, 143 tests, both 40-ticket dev runs and README link and metric checks passed. One live-model test was deselected. The public demo HTML showed sign-up but lacked New chat and Gmail. No deployment or dependency changes.

- 2026-12-22 — Expanded the private agent builder to six read-only tools with fictional DEMO-1001 email (Gmail), stock (Excel), ticket (Zendesk) and callback (Google Calendar) records alongside order and shipment lookups. No connected accounts, new dependencies or migrations. Ruff, Pyright and 143 fake-model tests passed. Chrome verified saved Gmail and Excel examples, evidence and the 390px tool list.

- 2026-12-22 — Implemented topic-filtered ShopNest retrieval, four optional tab-local exchanges, New chat, delivery guidance and one bounded correction. [Local Ollama transcripts](../evals/results/visitor_ollama_20261222.md) cover 42 turns and eight superseding policy retests. Latest results include 34 model acknowledgments with server-selected guidance, four full model replies and four verified policy fallbacks. Warm median 1.74s. All eight retrieved policy passages matched expected topics. Initial iterations exposed signup throttling, omitted IDs, invented contact details and unverified shipping assumptions. Fixed the clean-DB test fixture and browser readiness wait. Ruff, formatting, Pyright, 139 default tests, separate local Ollama RAG test and desktop/mobile Chrome passed. The final cancellation guard and policy formatting were checked via API and default suite after Chrome. [Structured output](https://docs.langchain.com/oss/python/langchain/models#structured-output) uses LangChain 1.5.2, Core 1.8.5, langchain-ollama 1.2.0 and LangGraph 1.2.24 unchanged. No deployment.

- 2026-12-22 — Retested the signed-in ShopNest API on disposable pgvector with all eight KB chunks and real local Ollama only. Three matched prompts at 45s gave two model replies per candidate. Llama 3.2 3B ran fully on GPU. Gemma 3 4B and Qwen 3.5 9B timed out on their first request. Five two-turn Llama conversations reached Ollama ten times, with five model replies and five offline substitutions. Unrelated return and damage passages triggered the generic fallback for the original delay. A reshipment follow-up incorrectly linked ₹100 credit to reshipment. This supersedes the earlier isolated-context result. No runtime changes.

- 2026-12-22 — Replaced the routine delay template with model-led troubleshooting in preview v4. ShopNest sends a bounded previous exchange for recognized delivery follow-ups, excluded from retrieval and treated as untrusted context. Added guidance for specific obstacles and repeat checks during outages. Local Ollama llama3.2:3b produced distinct replies for disputed delivery, unsuccessful calls, return to sender and a 15-day wait. Ruff, formatting, Pyright, 123 default tests and desktop/mobile Chrome passed. LangGraph 1.2.24, LangChain 1.5.2, Core 1.8.5 and langchain-ollama 1.2.0 unchanged. Hosted behavior unverified.

- 2026-12-22 — Updated visitor preview prompt v3 and added delivery-delay clarification, tab-local shipment follow-ups and verified tool or exact FAQ fallback on model errors. Ollama llama3.2:3b initially invented a credit payout. The tested delay and single matching credit policy now use deterministic replies. Other model replies can still miss empathy. Ruff, formatting, Pyright, 121 default tests and desktop/mobile Chrome passed on disposable pgvector. Four focused tests passed again after wording edits. LangGraph 1.2.24, LangChain 1.5.2, Core 1.8.5 and langchain-ollama 1.2.0 unchanged. Local only.

- 2026-12-17 — Prepared a 21-second launch preview, poster and caption under `brag-output/`. The staged ShopNest chat uses the seeded backpack order O-5004 on day 15 against the 14-day return window. Hyperframes 0.8.91 with GSAP 3.13.0 passed browser checks with five scene grouping warnings. Ruff, formatting, Pyright and 119 fake-model tests passed with disposable PostgreSQL.

- 2026-12-15: Removed obsolete Streamlit deployment instructions. Verified that the old console directories, package dependency, local installation, and Compose and Render service definitions are absent from the current project.

- 2026-12-15: Removed eight superseded prompt versions, CSS for the retired workspace-key panel, and generated leftovers from the Streamlit console. Active prompts and legacy draft import still work. Ruff, Pyright, 119 fake-model tests, and the desktop and mobile Chrome smoke passed against disposable PostgreSQL.

- 2026-12-14: Published scoped revision `61ebe2e` to the linked branch. Render deploy `dep-dcg0ksrt0ekc73fh2udg` went live and Vercel deployment `dpl_C9bqhbD7cj1ZLy2AHR5ieo1qDAhU` was promoted after staged signup, citations and quota persistence passed. Verified live signup, anonymous rejection, secure session cookies, the cited 14-day ShopNest and fictional 30-day private policy responses, the five-question minute limit, and rejection of question eleven with a midnight IST reset. Usage persisted across logout and login. Confirmed Gemini at startup and the existing Groq fallback and shared 50-question limit in Render settings. The live test did not force failover or exhaust the shared budget. Local Ollama readiness passed.
- 2026-12-14: Started a local visitor review at `http://127.0.0.1:8000/demo` with Ollama `llama3.2:3b` and isolated Postgres container `supportmesh-visitor-preview` on port 55434. Readiness passed. Anonymous chat returned 401. A separate fictional visitor received the cited 14-day answer and signed out. Hosted services were unchanged.

- 2026-12-14: Added email/password signup, seven-day sessions, one-time legacy import, a read-only ShopNest chat and private policy search in Phase 6. Revision `5b3aeac8f720` keeps drafts intact. The two modes share 10 questions per person and 50 overall per India day. PostgreSQL ranks private passages separately from ShopNest. TXT, Markdown, pasted text and text PDFs are supported. The approved packages are argon2-cffi 25.1.0, email-validator 2.4.0 and pypdf 7.3.1.
- 2026-12-14: Ruff lint and formatting, Pyright and 119 fake-model tests passed against disposable Postgres with CI settings. Chrome at 1440px and 390px covered signup, citations, saved policies, sign-out, cooldown and the separate staff approval workflow. A cold local Ollama request timed out and a subsequent answer lacked source IDs. After clarifying the [structured response](https://docs.langchain.com/oss/python/langchain/models#structured-output) instructions, two local `llama3.2:3b` runs passed the 30-day private policy, 14-day ShopNest policy and missing-evidence checks. Provider doubles verified one fallback and 512-token caps. Hosted rollout, live provider checks and cold-start reliability remain unverified. LangGraph 1.2.24, LangChain 1.5.2, LangChain Core 1.8.5, langchain-ollama 1.2.0, langchain-google-genai 4.5.3, langchain-groq 1.2.1 and Pydantic 2.14.4.

- 2026-12-11: Deployed adapter revision `b522014` on Render and enabled Gemini 4 Hydrogen with Groq GPT-OSS 120B fallback. Render and the Vercel proxy returned ready. Signed in to the public chat as a fictional customer and verified resolved tracking ticket `T-2ad2ea2c07b4` and policy ticket `T-49fc7c91b77f`. Both providers passed fictional tool and structured-output probes. A simulated Gemini SDK 429 exercised live Groq separately. Render log queries returned HTTP 503, leaving provider attribution for the browser replies unverified. Ruff, Pyright, and all 107 release tests passed with disposable pgvector.

- 2026-12-10: Initialized the Neon Free `supportmesh-demo` database with PostgreSQL 16, pgvector 0.8.7, Alembic head `b7e0a33fa416`, four fictional customers, and 12 orders. Deployed Render's free `supportmesh-api` Blueprint at revision `9a34a13` and promoted Vercel after checking the four-file frontend upload, same-origin `/v1` readiness, and uncached API responses. The public browser smoke verified login, order `O-5001` tracking, and customer isolation. A staff approval resumed ticket `T-fe7441326bc3`, showed its ₹6,400.00 refund reference in the original customer chat, and produced exactly one sandbox refund row for `O-5002`.

- 2026-12-10: Searched the signed-in Render Hobby workspace, including its Blueprints and workspace menu. No SupportMesh resource was listed. Prepared and reviewed an unsaved `SupportMesh` Blueprint from `codex/support-workspaces`, which plans one free `supportmesh-api` service. The Neon console required sign-in. No Render service or database was created.

- 2026-12-10: Verified Vercel CLI sign-in and created and linked `supportmesh` in the Hobby workspace. Render's example hostname returned HTTP 404 with `x-render-routing: no-server`. The GitHub repository had no deployment record for another URL, and the Render dashboard required sign-in. The Vercel project awaits a verified Render API origin.

- 2026-12-10: Configured Vercel to serve the existing workspace and proxy `/v1` to Render with caching disabled. The Vercel CLI build produced only the three browser assets and the API route. Ruff, Pyright, and all 109 tests passed against disposable Postgres. The previous Render example URL returned HTTP 404, and Vercel rejected the saved CLI login. Hosted deployment and Neon connectivity remain unverified.

- 2026-12-09: Installed AWS CLI 2.43.5 and AWS's `aws-amplify` v3 skill for Codex. Verified the installer signature, Amplify Gen 3 commands, and Node.js 24.14.1 with npm 11.11.0. AWS identity and Amplify app listing report missing credentials. Amplify can serve the browser workspace, and the Python API needs its own runtime. No cloud resources were created. Ruff, Pyright, and all 109 tests passed against disposable Postgres.

- 2026-12-09: Activated the local Gemini/Groq profile on port 8000. Gemini 3.5 Flash returned HTTP 504, so the profile uses Gemini 4 Hydrogen. Gemini and Groq passed live fictional tool and schema probes, and a simulated primary 429 reached live Groq. With Hydrogen as primary, a fictional damaged-item refund reached lead approval in 3.5 seconds on disposable Postgres and left the ledger unchanged. The local workspace and API readiness passed.

- 2026-12-09: Prepared a private local API profile with Gemini 4 Hydrogen as primary and Groq GPT-OSS 120B as fallback. Verified settings precedence, separate fixture credentials, and both adapters' tool and schema bindings offline. All 109 fake-model tests passed against disposable Postgres. Live synthetic verification awaits free-tier credentials.

- 2026-12-09: Verified the scoped frontend revision before push. The scoped revision passed 104 Python tests, Ruff, Pyright, and the desktop and mobile Chrome smoke against disposable Postgres. The approved refund produced one ledger entry and one action receipt.

- 2026-12-09: Made the [Agent Workspace](http://127.0.0.1:8000/) the default frontend. Removed Streamlit from the app, lockfile, local environment, Compose, and Render Blueprint. Replaced the Streamlit widget tests with a Chrome smoke that covers prompt preview, paginated history, exact ₹6,400.05 approval, same-ticket staff replies, and a 390 px customer chat. All 109 Python tests passed, and the Chrome smoke passed against the built UID 999 container and disposable Postgres. Reloaded the idle local API and stopped the old UI listeners. Hosted deployment is pending.

- 2026-12-09: Added the [Agent Workspace](http://127.0.0.1:8000/workspace/) with API readiness, team workload, conversation management, and a playground that shares its compact chat with the customer view. The browser uses the existing customer, worker, and lead APIs. In Chrome against fake models and disposable Postgres, verified tracking, lead rejection and same-ticket worker reply, a separate ₹6,400 approval with one ledger refund and receipt, cross-customer HTTP 404, and the 390 px chat. Ruff, formatting, Pyright, and 111 tests passed. Reloaded the idle local API and verified readiness and the workspace URL.

- 2026-12-09: Compared the local SupportMesh workflow with [Tidio Lyro](https://help.tidio.com/articles/lyro-explained/). The benchmark points to complete answers, reliable approval routing, and critic latency as the first priorities. Follow-on proposals are an explicit customer handoff control, a staff playground that shows answer sources, and review of recurring unanswered questions. The local verification steps below remain the next action.

- 2026-12-09: Backed up and reset the local demo database, cleared nine tickets and their history, and started the API and both consoles with six fresh customers and 16 orders. Ran 36 conversations on separate Postgres with Ollama `qwen3.5:9b` and the 60-second node deadline. The scorer counted 27/30 autonomous closures and 3/6 correct required staff routes, versus 27/30 and 6/6 on December 4. Manual review found that all three conditional cancellation replies left the customer's refund question unanswered, reducing complete autonomous resolutions to 24/30. Credit timed out in the critic 3/3 times. The ₹6,400 refund missed approval 3/3 times, once with a critic provider error and twice after citation objections. Zero unexpected ledger changes. First useful reply p50/p95 was 0.52/17.14 seconds among 30 scored replies. Full conversation settlement p95 was 103.84 seconds. [Benchmark transcripts](../evals/results/shopnest_portfolio_local_20261209.json)

- 2026-12-09: Added local demo customers `C-9011` and `C-9012` with four orders `O-9501` through `O-9504`, line items, and shipments. Verified both customer sign-ins after the API restart. Chrome tracking ticket `T-8a5f68b2a842` resolved with the seeded shipment, and the second customer received HTTP 404 for that ticket. Read-only policy checks verified cancellation eligibility and both refund approval outcomes.

- 2026-12-09: Updated the existing local database to Alembic head `b7e0a33fa416` and launched FastAPI with Ollama `qwen3.5:9b`. Opened the customer portal, IT support workspace, and API docs in Chrome. API readiness, both Streamlit health checks, customer ticket listing, and the staff dashboard returned HTTP 200.

- 2026-12-08: Paused production work for a local improvement pass. Fixed accepted tickets getting stuck during model initialization so the original chat remains open for staff handoff. The lead's approval form now shows the action, order, and exact currency amount before the decision. A running local Streamlit and FastAPI walkthrough confirmed a single ₹6,400 refund and the matching receipt in the original chat. The 110 fake-model tests, Ruff, and Pyright passed.

- 2026-12-08: Routed explicit delivery-credit requests for one order through deterministic triage and simplified the draft's shipping-policy claim. In targeted Qwen 3.5 9B checks, triage dropped from 10.8–31.0 seconds to 5–8 milliseconds. The baseline resolved 0/3 cases, the shorter draft resolved 0/3, and the compact-evidence and revised-citation variants each resolved 0/1. The last run hit the 60-second critic deadline. Every run handed off to staff with zero ledger changes. Delivery credit remains unsigned.

- 2026-12-08: Set Groq GPT-OSS 120B and Gemini 4 Hydrogen as the public-demo production candidates, with Gemini Flash-Lite as the benchmark control. Reserved Bedrock Haiku 5.5 and Sonnet 5.5 for optional paid staging tests. Ruff, Pyright, and all 106 fake-model tests passed with disposable Postgres. [Provider qualification](deploy.md#hosted-model-staging-gate)

- 2026-12-04: Documented the operator steps for Neon initialization, Render URLs and service secrets, staff roles, the optional GitHub deploy hook, and Gemini/Groq staging credentials. [Hosted setup](deploy.md#6-hosted-demo-setup-on-vercel-render-and-neon)

- 2026-12-04: Added the portfolio comparison runner, separate hosted provider credentials, and deadline-aware fallback for provider timeouts, rate limits, and outages. The runner checks tool calls and structured responses before matched synthetic repeats. Hosted Gemini/Groq and the public Render smoke remain pending. LangGraph 1.2.24, LangChain 1.5.2, LangChain Core 1.8.5, langchain-google-genai 4.5.3, langchain-groq 1.2.1, and Pydantic 2.14.4 were used. [LangChain provider configuration](https://docs.langchain.com/oss/python/deepagents/profiles)
- 2026-12-04: Three local Qwen 3.5 9B repetitions covered all 36 conversations at the existing 60-second node deadline. The agent autonomously resolved 27/30 eligible cases, routed 6/6 required staff cases correctly, and made zero unexpected writes. First useful reply p50/p95 was 0.52/20.62 seconds across the 33 cases with a useful reply or approval pause. Delivery credit hit the critic deadline 3/3 times and remains unsigned. [Local portfolio benchmark](../evals/results/shopnest_portfolio_local_20261204.json)
- 2026-12-04: Added a light, chat-first Streamlit 1.67.0 customer portal and named worker/lead dashboards, with atomic least-open-ticket assignment. The running Playwright walkthrough verified customer issue options, a same-ticket worker reply, lead approval, and exactly one ₹6,400 sandbox refund. All 106 tests, Ruff, formatting, and Pyright passed. The built Docker image ran as UID 999 and loaded the light theme, API, and Groq adapter. Recorded the local walkthrough for the portfolio.

- 2026-12-04: Compared 12 matched development conversations using local Qwen 3.5 9B and the 60-second node budget. The first candidate closed 7/10 eligible tickets autonomously versus 6/10 at baseline. The latest results by scenario, including targeted reruns after critic fixes, were 9/10 with both required staff routes correct, one avoidable handoff, and zero unexpected writes. The latest delivery-credit run timed out in the critic without issuing credit, so that workflow has no release sign-off. The live damaged-headphones walkthrough reached one ₹6,400 approval in 35.58 seconds with zero ledger changes before or after rejection. [Paired benchmark and retests](../evals/results/shopnest_autonomy_20261204.json).
- 2026-12-04: Implemented scoped order lookup and customer selection, separate action consent, version-checked policy answers, compact critic evidence, and transactional settlement receipts. The damaged-headphones API scenario reached approval by item name. Changing order eligibility before approval prevented the refund, and two concurrent approvals for the same balance issued exactly one refund. All 101 checks passed in the fake-model pytest suite, with Ruff and Pyright green. LangGraph 1.2.24, LangChain 1.5.2, langchain-ollama 1.2.0, and Pydantic 2.14.4 were used. [Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) [Structured output](https://docs.langchain.com/oss/python/langchain/structured-output).
- 2026-12-03: Configured local sandbox sign-in for C-1001, C-1002, and IT support. Both portals now use the host Uvicorn API. Verified the three logins and cross-role rejection without submitting tickets.
- 2026-12-03: Added the ShopNest customer portal and the IT support workspace. Staff can find shared escalations and pending approvals, review decision and execution history, reply on the original ticket, and resolve handoffs. Customer keys scope both ticket history and replies to one fictional account. A running Streamlit smoke with fake models and disposable Postgres verified both interfaces, customer isolation, rejection, and exactly one ₹6,400 refund after approval. New refund and credit references survive phone redaction.
- 2026-12-03: Repeated the seven-case local Ollama matrix three times on fresh disposable fixtures. Expected results fell from 18/21 to 17/21 because the critic twice rejected one standard-return answer and escalated that ticket. All three standard-return runs were slower at 128–152 seconds versus 80–120 seconds. The same three delivery-credit runs timed out at the 60-second critic deadline. The 120-second diagnostic again recorded exactly one ₹100 credit, with 62 seconds in the critic and 80 seconds to the settled API status. Tracking and cancellation stayed at 16 and 32 seconds. No unintended business writes or incomplete passing critic verdicts were found. The automated suite had 90 passes and one intermittent approval/conversation mismatch caused by phone redaction masking a generated refund reference. A seeded sample of 10,000 synthetic references reproduced the masking on 1,090. Ruff, formatting and Pyright passed. Application code was left untouched.
- 2026-12-02: Implemented verified tracking, cancellation and delay-credit proposals, policy-specific refund denial and escalation, strict critic v3 verdict validation with one repair, and the return-policy redaction fix. Fresh Ruff, formatting, Pyright and all 91 tests passed. Three runs of seven live Ollama `qwen3.5:9b` scenarios matched 18 of 21 expected outcomes with zero unintended writes and zero incomplete passing critic verdicts. Tracking completed in 16 seconds of API polling, packed cancellation in 32 seconds, and refund-limit handoff in 16 seconds with the policy code recorded. The three delayed-credit cases all hit the 60-second critic deadline. A separate run with a 120-second local-only deadline passed after a 66-second critic step and recorded exactly one ₹100 credit. The standard return reply retained the 14-day answer without address masking in all three runs. LangGraph 1.2.24, LangChain 1.5.2, langchain-ollama 1.2.0 and Pydantic 2.14.4 were used. [Structured output reference](https://docs.langchain.com/oss/python/langchain/structured-output).
- 2026-12-02: All 75 regression tests passed with fake models. Seven sequential FastAPI scenarios using local Ollama `qwen3.5:9b` and disposable ShopNest data reached a stable status in 40–128 seconds. Refund rejection and final-sale denial worked without business-state changes. Tracking and refund-velocity cases hit critic deadlines, while cancellation and delayed-shipment credit hit resolver deadlines. The return-policy answer gave the correct 14-day window, but the address redactor removed the day-15 sentence. Two of three passing critic verdicts omitted all language check fields. Priorities for follow-up are bounded read/action planning, validation of complete critic checks, policy-specific escalation reasons, and a redaction regression case.
- 2026-12-02: Ran a three-turn damaged-headphones ticket `T-4bd5e061e4f1` through the local FastAPI/Ollama `qwen3.5:9b` stack with fresh ShopNest records in disposable Postgres. It asked for an order ID, rejected an order belonging to a different customer, and verified the owned order's SKU, price, and eligibility. The correct order reached human approval after about 32 seconds of polling. Postgres showed zero refunds before approval and exactly one ₹6,400 sandbox refund afterward. The confirmation appeared on the same ticket. The critic verdict passed, but its recorded checks included only the deterministic policy fields.
- 2026-12-02: Fixed escalation on clear damaged-item refund requests. The resolver checks the customer's order and refund eligibility before creating a proposal for an explicit full-refund request. The critic v2 prompt uses structured tool evidence and checks grounded facts with positive wording. In the live Streamlit smoke `T-04173ce1a35b`, local Ollama `qwen3.5:9b` reached human approval, the button resumed the same ticket, and the chat confirmed the simulated ₹6,400 refund. This smoke used disposable Postgres.
- 2026-12-02: Added **Approve and continue** and **Reject and escalate** to pending tickets, configured a separate sandbox approver token, and made successful approvals append a confirmation based on the executed action. Ruff, formatting, Pyright, and all 74 tests passed. A running Streamlit instance confirmed the ₹6,400 refund and customer reply on the same ticket using a disposable local API and fake models. The Ollama smoke escalated after a resolver timeout before reaching approval.
- 2026-12-02: Fixed repeated order-ID prompts on damaged-item tickets. Follow-ups explain where to find the ID, distinguish customer IDs, and escalate when the same guidance would repeat. Removed the live agent trace and event polling from the console. The audit endpoint still serves redacted events. All 74 tests, Ruff, and Pyright passed. Local Qwen reproduced the corrected conversation through handoff, and a running Streamlit check verified the reply input and two-request polling.
- 2026-12-02: Added two-way ticket conversations to the console and API. Customers can answer the bot's questions on the same ticket, and the next run uses the original request and recent conversation. The transcript uses existing redacted ticket events. Follow-ups keep the existing refund approval path and reject stale or duplicate submissions. The isolated suite passed all 73 tests, including restart, wrong-customer order, corrected reply, and approval.
- 2026-12-02: Local Qwen sandbox smoke `T-f6cb0d6e37c4` requested an order ID in 12.3 seconds and sent the verified ₹6,400 damaged-item refund for human approval 81.5 seconds after the reply. The existing critic reported a passing verdict alongside a false `polite_and_scoped` flag. No refund was executed in the live-model smoke. The running Streamlit reply control passed against a mock API, and the updated local API and console health checks passed.
- 2026-12-02: Local traces showed two damaged-item tickets without order IDs hit the old 300-second resolver limit and finished after 332–336 seconds. On the newer settings, the first reproduction still escalated after Ollama stopped responding during its second resolver call. Damaged-item tickets without an order ID now get a deterministic clarification reply with no proposed actions. Other resolver requests use the v3 prompt to reduce unnecessary lookups. Escalation replies now use a template.
- 2026-12-02: With Ollama `qwen3.5:9b`, local API smoke ticket `T-962887c41ad1` asked for the order ID within 24.2 seconds as measured by polling. The console health check passed. Ruff, formatting, Pyright, and all 70 tests passed. Integration tests ran against disposable local Postgres.
- 2026-12-02: Applied the Ollama HTTP inactivity timeout through its client configuration, capped generation at 512 tokens per call, and lowered the graph node deadline from 300 to 60 seconds. A local Qwen smoke ticket resolved in 146.6 seconds.

- 2026-12-01: Fixed console ticket detail polling and added a reply card plus a live agent trace that refreshes every 3 seconds. Node start/completion audit events now commit independently so the console can see them during a run.
- 2026-12-01: Real local API smoke ticket `T-578ad2c61faf` showed live `node_started` events and a completed resolver, then the Qwen critic exceeded the prior 180-second budget. The API returned a reply with a fail-closed escalation. Raised the local/default per-node budget to 300 seconds; restart the backend to load this setting.
- 2026-12-01: Ruff, formatting, Pyright, the focused live-trace persistence unit test, and a Streamlit AppTest render passed. The broader graph unit file was stopped after it stalled against the configured local model; it was not counted as passing.
- 2026-12-01: Diagnosed console 429s: the previous 3-second fragment made 40 status/trace requests per minute against a 20-request API-key limit. Changed polling to 12 seconds (about 10 requests/minute). Verified local development uses Ollama `qwen3.5:9b`, not Gemini.

## Next action

Check standalone greetings and order follow-ups during the next approved hosted smoke test. Review repeated shipment details in local model replies.

After the next approved release, repeat the README visitor walkthrough on the hosted demo and check that New chat and the six tool controls are visible.

After an approved release, verify all six tool examples in a fresh hosted draft.

Review the [local transcripts](../evals/results/visitor_ollama_20261222.md) for repetitive acknowledgments and unnecessary FAQ follow-ups. Keep the hosted comparison pending approval.

Compare the four delivery scenarios and short follow-ups on hosted providers after an approved release.

Verify visitor follow-ups and model failures with fictional data during hosted qualification. Check provider error types before attributing the intermittent outage.

After preview approval, export the launch MP4, apply the poster to frame zero and verify picture and sound.

Continue the matched hosted provider qualification after the visitor release.
The production smoke uses synthetic data and normal provider routing. Validate
live fallback behavior separately in an isolated environment.

1. Profile the local delivery-credit critic with the verified evidence and measure
   model decoding time and verdict quality before changing prompts or routing.
   Require 3/3 correct credit receipts with matching customer replies. Exercise
   tracking, cancellation, damaged-item refunds, policy questions, and handoff
   against the same ownership and consent rules.
2. Walk through the workspace with the local Ollama configuration on desktop
   and a narrow viewport. Check how users find an existing ticket, continue a
   clarification, and review a proposed refund before approving or rejecting it.
3. Reproduce the high-value refund critic failures and the incomplete
   cancellation-refund answer from the December 9 benchmark. Repeat the
   matched cases after fixes with fresh fixtures and the same 60-second node
   deadline. Compare complete answers, staff outcomes, latency, and ledger changes.
4. Reproduce interrupted queued work and approval resume across an API restart.
   Verify that staff can pick up interrupted cases and that existing receipts are
   reconciled exactly once. Return to provider qualification after a local review.
5. Run the matched synthetic provider matrix with Gemini 4 Hydrogen and Groq
   GPT-OSS 120B. Include a forced transient failure during a resolver tool
   conversation before treating the hosted smoke test as full provider qualification.

For later hosted smoke tests, use an unused fictional refund fixture. The
initial deployed smoke settled the refundable balance on `O-5002`.

## Phase checklist

- [x] Verify visitor greetings, follow-up context, prompt caching and chat resets locally
- [x] Phase 6 visitor authentication, policy retrieval and shared quota checks on local fixtures
- [x] Hosted visitor release
- [ ] Broader hosted provider qualification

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
- [x] Document local approval and agent builder screenshots, recent conversation results and the hosted demo boundary
- [x] Separate delivery guidance from policy evidence and retest reshipment and fallback behavior locally
- [x] Check detailed delivery complaints reach the model and retain relevant follow-up context locally
- [x] Local visitor delivery clarification, tracking follow-ups and preview failure regressions
- [x] Customer chat and scoped ticket history, worker assignment, lead approvals, and same-ticket staff replies
- [x] Homepage and private agent setup with Q&A resources, sample lookups, and a rate-limited preview verified locally
- [x] Hosted sign-up, FAQ evidence, both sample lookups, and rate-limit recovery verified in Chrome
- [x] Non-root runtime image serving the browser workspace and API, Compose services, health check, Render Blueprint, and deploy hook
- [x] README pitch, architecture, results, quickstart and limitations sections
- [x] Hosted Vercel, Render, and Neon demo plus browser smoke test
- [ ] Security checklist fully verified in CI and on the hosted demo
- [x] Local portfolio walkthrough recording
- [x] SupportMesh launch preview, poster and share copy
- [ ] Approved launch MP4 with poster as first frame

#### Phase 6 security checklist
- [x] API key and separate approver-token checks, rate limit and message cap covered by existing API security tests
- [x] Customer-scoped read tools, write-tool import boundary, prompt-injection and PII-redaction controls covered by existing security tests/evals
- [x] Idempotent writes and approval replay covered by existing integration tests
- [x] Runtime image built; verified UID/GID 999 (`supportmesh`); `.dockerignore` excludes `.env`
- [x] Hosted blueprint defaults to fake LLM/embeddings and caps tickets per day at 50
- [x] Local `pip-audit` found no known vulnerabilities in installed dependencies (the local, unpublished `supportmesh` package was skipped)
- [ ] Gitleaks and all CI jobs pass on GitHub; workflow is configured but no pushed run is available in this session
- [ ] Demo retention cleanup for tickets older than 30 days is not automated yet

## Decisions log

| Date | Decision | Reason |
|---|---|---|
| 2026-11-29 | Non-refundable tags (`final_sale`, `digital`, `gift_card`) block refunds even on damaged claims | Fail-closed interpretation of `docs/design.md` §4.1 |
| 2026-11-29 | `shipments` table added alongside `orders`; `kb_chunks.embedding` uses `Vector(384)` | Supports `get_shipment_status` and `bge-small-en-v1.5` / `FakeEmbedder` |
| 2026-11-29 | `EMBEDDING_PROVIDER=fake` default in `config.py` (with `ollama` supported) | Allows offline/CI seed and retrieval tests without Ollama running |
| 2026-11-30 | `LLM_PROVIDER=fake` default in `config.py`; `seed.py` anchors relative day offsets to UTC noon today | Allows reproducible offline/CI evals without Ollama or paid keys yet; boundary day offsets never rot |
| 2026-11-30 | Phase 5 comparisons use the deterministic fake LLM and fake embeddings | Runs finish in seconds without paid calls; results are harness checks, not claims about a real model |
| 2026-12-01 | Phase 6 hosting target is Render + Neon, using free plans | Selected by the human; deployment remains opt-in via Render secrets and no paid provider is configured |
| 2026-12-01 | Render demo defaults to fake LLM and embeddings with a 50-ticket daily cap | Avoids paid model calls until the human selects a provider and configures a spend limit |
| 2026-12-09 | Serve the frontend from FastAPI on the same origin as the ticket APIs | Replaces the separate console services with one runtime and keeps browser access scoped by the existing credentials |
| 2026-12-26 | Match only standalone greetings and ignore them when rebuilding the active topic | Preserve support questions and follow-ups within the four-exchange window. Existing quotas still apply. |

Seeded decisions awaiting human input (see `docs/design.md` §10): default model for local dev, hosted model if desired, embedding model, and MCP stretch in or out. Hosting choice A is resolved.

## Versions used

Record the exact versions the agent actually installed and the docs it relied on.

| Package / tool | Version | Notes |
|---|---|---|
| Python | 3.12.13 | Managed via `uv` |
| langgraph | 1.2.24 | [Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) and [persistence](https://docs.langchain.com/oss/python/langgraph/persistence) for clarification and follow-up turns |
| langchain | 1.5.2 | |
| langgraph-checkpoint-postgres | 3.2.1 | |
| fastapi | 0.165.0 | |
| streamlit | 1.67.0 | Historical Phase 6 console, retired |
| uv | 0.12.1 | Lockfile and container build |
| AWS CLI / Amplify skill | 2.43.5 / v3 | [Amplify Gen 3 setup](https://docs.aws.amazon.com/amplify/latest/userguide/deploy-with-ai-agents.md) |
| Vercel CLI / Node.js | 58.9.0 / 24.14.1 | [Programmatic Vercel configuration](https://vercel.com/docs/project-configuration/vercel-ts) |
| Neon CLI / hosted pgvector | 9.15.3 / 0.8.7 | Hosted database runs PostgreSQL 16 |
| sqlalchemy | 2.1.9 | |
| pgvector (extension) | pg16 (`pgvector/pgvector:pg16`) | Python `pgvector==0.5.1` |
| langchain-ollama / ollama | 1.2.0 / 0.6.3 | Verified against installed adapter and client |
| LLM model (local) | qwen3.5:9b | Local timeout smoke test |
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

### 2026-12-01 / Phase 6 (in progress)
- **Done:** Implemented a Streamlit ticket console with constant-time access-key gate, ticket submission/status, approve/reject using the separate approver token, and redacted audit events. Added `CONSOLE_API_URL` and `CONSOLE_ACCESS_KEY` central settings, locked Streamlit 1.67.0, shared multi-stage non-root Docker image, API/console Compose services, Render + Neon free-plan Blueprint, post-CI Render deploy hook workflow, CI dependency/secret scans and image build, and README limitations/quickstart updates. Human selected Render + Neon. Hosted blueprint uses fake providers and caps the demo at 50 tickets per day.
- **Tests / checks run and result:** Ruff lint passed; Ruff format check passed (80 files); Pyright reported 0 errors; pytest passed (66 tests); Compose and deployment YAML parsed; `git diff --check` passed; Docker image built and runtime verification reported UID/GID 999 (`supportmesh`) and Streamlit 1.67.0; local `pip-audit` found no known vulnerabilities and skipped only the unpublished local package. Gitleaks/GitHub workflow has not run on a pushed branch.
- **Open questions for the human:** Configure the Neon database and Render service secrets, then provide deployed API and console URLs for smoke test and recording. Hosted LLM provider remains unselected; no paid service is configured.
- **Next action:** Provision the free services, enable pgvector, run migration and seed from a trusted local machine, configure secrets, then deploy and smoke test.

### 2026-12-01 / Phase 6 local-model trace run
- **Done:** Configured the ignored local `.env` to use Ollama `qwen3.5:9b` and `GRAPH_NODE_TIMEOUT_SECONDS=90`; added a 30-second default node-timeout setting for the API; disabled SQLAlchemy echo because bound SQL values include ticket text; stamped audit events with UTC application timestamps so multi-node runs sort chronologically. Ran ticket `T-f93ccf6df991` through local FastAPI + Ollama: resolved policy question, critic passed, no proposed write actions, 8 ordered events. Local embeddings remain fake to match the existing 384-dimensional vector index.
- **Tests / checks run and result:** Ruff lint passed; Ruff format check passed (80 files); Pyright reported 0 errors; redaction + metrics unit tests passed (9). Local API health and Streamlit returned HTTP 200. A real-model run with the default 30-second node budget and smaller-model trials exposed resolver/grounding failures that escalated without executing writes. The complete unit suite did not finish in this environment; the HITL integration fixture was not run because it deletes/reseeds the configured local ticket database. `git diff --check` passed.
- **Open questions for the human:** None for the local run. The hosted demo still needs Neon/Render configuration and a hosted smoke test.
- **Next action:** Provision the free services, enable pgvector, run migration and seed from a trusted local machine, configure secrets, then deploy and smoke test.

### 2026-12-10 / Phase 6 agent setup
- **Done:** Added the SupportMesh homepage and a private draft workflow inspired by [Lyro setup](https://help.tidio.com/articles/lyro-a-quick-setup/) and [Lyro Playground](https://help.tidio.com/articles/test-lyro/). Workspace keys reopen saved agent settings, Q&As, and read-only sample lookups. Preview replies show knowledge and tools used. The default test limit is five per workspace per minute.
- **Tests / checks run and result:** All 110 tests passed with disposable Postgres, along with Ruff, Pyright and JavaScript syntax checks. Chrome verified desktop and 390 px layout, signup, sign-in, draft persistence, replies and evidence, HTTP 429, and the existing customer/worker/lead flows. Local Ollama 0.32.1 with `qwen3.5:9b` answered the saved FAQ and sample shipment test through the API. The new migration preserved an existing customer row, and the wheel included the new pages, assets, and prompt. Preview uses the [ChatOllama integration](https://docs.langchain.com/oss/python/integrations/chat/ollama) in `langchain-ollama` 1.2.0 and LangChain 1.5.2.
- **Next action:** Verify onboarding on Vercel and Render during the next hosted rollout after the additive database migration.

### 2026-12-10 / Phase 6 hosted agent setup release
- **Done:** Pushed the homepage and onboarding in `7629a4e` and the Render startup fix in `e3059e8` on `codex/support-workspaces`. Render applied the additive draft migration through the container startup script before Vercel promoted the new pages to the public demo.
- **Tests / checks run and result:** The scoped revision passed all 105 Python tests, Ruff and Pyright. The Docker image ran as UID 999 and passed the local Chrome smoke. On the public demo, Chrome verified sign-up, key sign-in, saved FAQ evidence, order lookup, shipment tracking, the 390 px layout, and five HTTP 200 responses followed by HTTP 429 with `Retry-After: 60`. The test control re-enabled after 60 seconds and the retry returned HTTP 200. The public readiness and legacy ShopNest chat URLs also passed.
- **Next action:** Continue the Phase 6 model quality and recovery checks above.
