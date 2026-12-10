# AgentOps

AgentOps is a workspace-based platform for running AI agents, evaluating responses against references, and comparing models on the same cases. Executions, tool calls, evaluation scores and estimated costs are stored in the database and drive the dashboard.

## Run with Docker Compose

Requires Docker with the Compose plugin. From the repository root:

```sh
docker compose up --build
```

Open **http://localhost:8080**, create an account, then select **Open demo**. Playground includes three ready-to-run examples for document Q&A, word counting, and arithmetic. Select a starter card to load its sample prompt, then click **Run agent**. The demo also includes 20 developer-fundamentals cases and a paired model comparison.

Compose starts PostgreSQL, Redis, a one-shot Alembic migration, FastAPI, an execution worker and the frontend proxy. PostgreSQL data survives container restarts. Configure secrets before using the application on a shared host. `docker compose down` stops the local stack and retains the named database volume.

### Connect a real provider

1. Select your live workspace.
2. In **Settings → Model providers**, choose OpenAI, Gemini or Ollama. Save credentials for a hosted provider and enter a model ID. Configure `ENCRYPTION_KEY` before saving hosted credentials.
3. Open **Playground** to try Note summarizer, Action item extractor, or Documentation assistant. AgentOps creates these agents using the first configured model. You can edit them under **Agents**, or create an agent of your own.
4. Add dated input and output prices in **Settings → Pricing registry** to enable estimated costs. Enter USD per million tokens. Zero is valid for a local model.

The Ollama URL is set by the deployment operator. For Compose, set `OLLAMA_COMPOSE_URL` to the URL reachable from the worker container. Install the desired model on the Ollama host. Configuring one provider is sufficient.

API and provider references are available in the [Compose OpenAPI UI](http://localhost:8080/docs), [direct API OpenAPI UI](http://localhost:8000/docs), [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create), [Gemini API](https://ai.google.dev/api) and [Ollama API](https://docs.ollama.com/api/introduction).

## Develop locally

Use Python 3.11+ and Node 22+. Run the commands in two terminals. Activate the virtual environment using the command appropriate to your shell. PowerShell can use `.venv\Scripts\python.exe` directly.

```sh
python -m venv .venv
# POSIX activation
. .venv/bin/activate
cd backend
python -m pip install -r requirements-dev.txt
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --port 8000
```

```sh
cd frontend
npm ci
npm run dev
```

Open **http://localhost:5173**. The development defaults use SQLite and an in-process queue consumer. To develop against PostgreSQL and Redis, set `DATABASE_URL` and `REDIS_URL`. Set `INLINE_WORKER=false` and start `python -m app.worker` in a separate terminal. Run Alembic migrations before starting either process. Do not run exploratory tests against a database containing user data.

To create demo data for an existing account from the command line, run `python -m app.seed developer@example.com` from the backend directory with its environment active. A running worker will process the queued records. Reset a demo workspace from its settings. Live and demo providers are mutually exclusive at the workspace boundary.

### Configuration and deployment

Copy `.env.example` to `.env` and set the environment values for your deployment. Generate secrets independently. For example:

```sh
python -c "import secrets; print(secrets.token_urlsafe(48))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Use the outputs for `JWT_SECRET` and `ENCRYPTION_KEY` respectively. Keep the encryption key stable with the database backup. Set `PRODUCTION=true`, use a TLS reverse proxy in front of the loopback-bound frontend, and set `CORS_ORIGINS` to the exact external HTTPS origin. Compose keeps the database, Redis and API on its service network. Keep PostgreSQL backups, restrict network access to Redis and Ollama, and supply operator-managed secrets in your deployment environment. Use a URL-safe PostgreSQL password in the Compose database URL or supply a correctly URL-encoded DSN to the backend directly.

Set `OTLP_ENDPOINT` to a collector's HTTP trace endpoint to export model spans without prompts, responses or credentials. Execution input and output remain in workspace-scoped application records for authorized debugging. HTTP access logging in the container is disabled to avoid retaining trace search queries.

### Tests

```sh
# From backend/ with its environment active
python -m pytest -q

# From frontend/
npm ci
npm run build
npm test
npx playwright install chromium
npx playwright test
```

The Playwright test uses `http://localhost:8080` by default. Point `AGENTOPS_E2E_URL` at a running development frontend to use that stack instead. It writes a test account and demo runs to the configured database. Backend test defaults use a temporary SQLite database. To exercise a disposable PostgreSQL database and Redis, set `AGENTOPS_TEST_DATABASE_URL` and `AGENTOPS_TEST_REDIS_URL`. The backend fixture recreates its schema. GitHub Actions also builds and starts the Compose stack and runs the workflow against it. Provider tests use deterministic mocked HTTP responses.

## Workflows

**Overview** shows recent runs and their summary. **Playground** contains starter examples and the agent editor. **Runs** holds run history and usage. **Settings** manages providers and workspace access. Open **Advanced → Evaluations** for benchmarks, datasets, and model comparison.

- **Agents and Playground.** Versioned agent settings, conversational, retrieval, tool and LangGraph execution, optional bounded conversation memory, and a reference-grounded evaluation for each run.
- **Datasets.** Manual cases and all-or-nothing CSV or JSONL import. `prompt` is required. Optional fields are `reference`, `context`, `output_format`, `schema_definition`, `expected_tools` and `metadata`. In CSV, encode structured fields as JSON cells. Export a dataset to get a concrete JSONL example.
- **Benchmarks and comparisons.** Each execution stores a copy of its case and effective configuration. Comparison models share the same case snapshots and evaluation configuration. Results can be exported to PDF, CSV or JSON.
- **Tracing.** The trace explorer shows persisted events, tool inputs and responses, timings and scores. A WebSocket delivers snapshots while a run is active. The UI falls back to a REST refresh when the socket is unavailable.
- **Monitoring.** Background checks cover latency, execution failures, score drops, token growth, spend and provider connection or 5xx errors. Score and token rules compare consecutive windows. A rule can have one active alert at a time, and a sustained breach can trigger again after resolution.
- **Access.** Owners manage credentials and membership. Editors can create and run workspace resources. Viewers can browse and export existing records. JWT access tokens expire after 15 minutes, and the HttpOnly refresh cookie rotates on use.

## Evaluation and billing semantics

Weights are normalized over scored, positively weighted metrics. Individual scores are 0–1, and the weighted overall score is 0–100. Missing references or evaluator models yield an unavailable score for dependent metrics. Configure a judge for semantic correctness, relevance, context precision, semantic context recall, and task completion. Configure a compatible embedding model for semantic similarity. The response format and ordered tool calls are checked deterministically.

By default grounding uses direct text matching. Without a judge, missing quotation matches leave the hallucination check inconclusive. A configured judge can classify a claim as contradicted and must return a source quotation that is found in the supplied context. This is a bounded, evidence-linked judgment, and may miss claims or misread source meaning. Overview calculates the contradiction rate over conclusive checks and shows their coverage.

Token counts reflect provider-reported agent generation usage where available, including successful planning and tool-selection invocations. Unavailable counts and prices remain null. Dashboard totals use available measurements and show coverage. Demo usage counts whitespace-separated words and uses demo-only example prices. Live costs are estimates from the dated registry and exclude judge and embedding requests, failed request usage the provider did not report, billing discounts and provider-specific tiers.

## Architecture and remaining limits

The React and TypeScript client uses Vite, Tailwind, shadcn-style Radix primitives, TanStack Query, React Router and Recharts. FastAPI exposes versioned REST routes and an authenticated WebSocket. PostgreSQL is the durable queue and record store. Redis provides worker wakeups, trace notifications and distributed REST rate limiting. PostgreSQL row locks and conditional state transitions guard queue ownership and finalization. Work abandoned after a worker crash becomes timed out when its lease expires.

Retrieval uses lexical ranking of supplied passages. Tool execution supports the bounded calculator and word-count tools. Semantic evaluation uses the configured provider adapter with custom contracts. Ragas, Hugging Face model loading, arbitrary LangGraph editing and external alert destinations are outside the implemented scope. Report generation currently covers benchmark and comparison runs. Standalone re-evaluation runs in the HTTP request with bounded judge time. Reports generated during a run show the results available at download time.

See [implementation status](docs/implementation.md) for the phase checkpoints and verification notes.
