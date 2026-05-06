# Code Sherpa

Semantic code exploration: ingest local (or GitHub-cloned) repositories, index **chunks + vectors + Oracle Text** in **Oracle Database 26ai** (or 23ai+ with `VECTOR`), and ask natural-language questions via a **FastAPI** backend and **React** UI. Embeddings use **CodeRankEmbed** (`nomic-ai/CodeRankEmbed`) through **sentence-transformers**. Retrieval and explanations use **LangChain**; multi-step navigation uses **LangGraph** (`create_react_agent`) with **search_code**, **read_file**, and **list_files** tools.

## Prerequisites

- **Python 3.10+** recommended (3.9 supported with `eval-type-backport`).
- **Node.js 20+** for the frontend.
- **Oracle Database** with `VECTOR` datatype and (optionally) **Oracle Text** (`CTXSYS`) for hybrid search.
- **OpenAI-compatible API key** for the chat model (unless `LOCAL_MODE=true`, which skips agent/LLM calls and uses retrieval-only fallbacks).

## Configuration

Copy `.env.example` to `.env` at the **repository root** (recommended) or under `backend/`, or set variables in the process environment. The backend loads env files in order: repo root `.env`, then `backend/.env`, then `./.env` (later files override earlier ones).

Required for full operation:

| Variable | Purpose |
|----------|---------|
| `ORACLE_USER`, `ORACLE_PASSWORD`, `ORACLE_DSN` | Oracle connect (Easy Connect: `host:port/service`) |
| `OPENAI_API_KEY` | LLM + classification (unless `LOCAL_MODE=true`) |

Important optional variables (see `.env.example` for the full list):

- `EMBEDDING_MODEL` (default `nomic-ai/CodeRankEmbed`) — queries use the prefix required by the model (handled in code).
- `DATA_DIR` — parent directory for GitHub clones (`./data/repos/<id>`).
- `CORS_ORIGINS` — comma-separated origins for the UI (default includes Vite dev server).
- `RATE_LIMIT_DEFAULT` — SlowAPI default bucket for mutating routes (e.g. `200/minute`).
- `ORACLE_STRICT_SEARCH_INDEXES` — if `true`, failed vector/text index DDL fails migration (default `false`; failures are recorded in `cs_schema_meta`).
- `ORACLE_READINESS_REQUIRE_INDEXES` — if `true`, `GET /api/ready` stays 503 until indexes are clean.
- `RETRIEVAL_*` — hybrid top-k, RRF `k`, minimum vector similarity, slow-query log threshold, exact-identifier boost.
- `INGESTION_CHECKPOINT_EVERY_N_FILES` — how often ingestion flushes resume checkpoint + metrics.
- `AGENT_MAX_TOOL_CALLS` — bounds LangGraph recursion together with `AGENT_MAX_ITERATIONS`.
- `LOG_JSON` — emit structured JSON logs to stdout (includes `request_id` when inside a request).
- `APP_EXPOSE_ERROR_DETAIL` — if `true`, JSON 500 responses include exception text (default `false` for releases).
- `EPISODIC_MAX_ENTRIES` / `EPISODIC_RETENTION_DAYS` — episodic pruning after each episode write.

## Database schema

On API startup, if Oracle is configured, the app runs idempotent DDL from `codesherpa/database/schema.py` (tables `cs_*`, optional vector and context indexes).

**Pre-production validation (real Oracle 26ai):** (1) Run `POST /api/admin/init-schema` twice; idempotent DDL should not error on re-run. (2) Match `EMBEDDING_DIMENSION` to your `VECTOR` column (default 768, `FLOAT32`). (3) If vector or text index creation is skipped, check `cs_schema_meta` and expect hybrid search to still return text + exact-identifier legs, with any issues called out in API `retrieval` warnings or chat “Retrieval notes”. (4) After restart, verify chunks/files/memory rows still serve search and chat. (5) Re-ingest unchanged sources and confirm skips via ingestion metrics/checkpoints.

You can also call:

```http
POST /api/admin/init-schema
```

## Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cd ..                       # .env at repo root
uvicorn codesherpa.main:app --reload --host 0.0.0.0 --port 8000 --app-dir backend
```

Or:

```bash
cd backend && source .venv/bin/activate
python -m codesherpa.main
```

Health: `GET http://127.0.0.1:8000/api/health` (liveness; cheap)

Readiness: `GET http://127.0.0.1:8000/api/ready` — Oracle reachable, schema head, and (optionally) search indexes; returns **503** until ready when `ORACLE_READINESS_REQUIRE_INDEXES=true` or schema lags.

## Frontend

```bash
cd frontend
npm install
npm run dev
```

Vite proxies `/api` to `http://127.0.0.1:8000`. Open `http://127.0.0.1:5173`.

## Usage flow

1. **Projects** — create a project from a **local path** or **GitHub URL** (shallow clone into `DATA_DIR/repos/<id>`).
2. **Ingest** — run ingestion; the UI subscribes to **SSE** (`/api/projects/{id}/ingestion/stream?job_id=...`) for progress events. The UI reconnects with backoff on transient errors. To **resume a failed job**, POST `/api/projects/{id}/ingest` with JSON `{"resume_job_id": <id>}` (or enter the job id on the Projects page). Ingestion uses **content hashes** for idempotency, **sorted file iteration** for stable checkpoints, and **atomic** delete+insert of chunks per file to avoid empty indexes after partial failure.
3. **Explorer** — select project, browse indexed paths, chat with follow-up mode; citations jump to **line ranges** in the code viewer. Enable **Debug retrieval** to see hybrid rank diagnostics when the API returns `retrieval_debug`.
4. **Memory** — add/edit/delete **semantic** notes; browse/delete **episodic** history; search memory (keyword + vector RRF blend).

### Retrieval evaluation harness

- **Mock / CI (no DB):** `python3 scripts/evaluate_retrieval.py --mock-only` — prints fixture tree + RRF demo + exact-boost check.
- **Live (Oracle + indexed project):** `python3 scripts/evaluate_retrieval.py --project-id <id>` — runs benchmark queries from `fixtures/benchmark_queries.json`.
- **Legacy script:** `cd backend && python scripts/eval_retrieval.py --project-id 1` (custom `--queries`).

### Docker

**Production-style (Oracle optional in `.env`; empty `ORACLE_*` still runs API for `/api/health`):**

```bash
docker compose build && docker compose up
```

**API hot-reload for local dev:**

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

Point `ORACLE_DSN` at a reachable database (e.g. `host.docker.internal:1521/...` on Docker Desktop). The **web** service proxies `/api` to the **api** service. For Vite against a remote API hostname, set `VITE_API_PROXY_TARGET`.

### Scripts & Makefile

| Command | Purpose |
|---------|---------|
| `./scripts/setup.sh` | Backend venv + `pip install -e ".[dev]"` + `npm ci` |
| `./scripts/lint.sh` | Ruff check/format, mypy, frontend typecheck + Prettier |
| `./scripts/test.sh` | Pytest with Oracle env cleared (pass `pytest -k ...` args) |
| `./scripts/seed.sh` | `python -m codesherpa.dev_seed` (SKIP if no Oracle; creates `sample_repo_fixture`) |
| `./scripts/run.sh` | Prints exact dev commands for API + UI |
| `make setup` / `make lint` / `make test` / `make seed` / `make docker-dev` | Wrappers |

## Quality gates (local & CI)

- **Backend:** `ruff check`, `ruff format --check`, `mypy` (scoped packages in `pyproject.toml`), `pytest`.
- **Frontend:** `npm run typecheck`, `npm run format:check`, `npm run build`.
- **Oracle tests:** `@pytest.mark.oracle` items run only when `ORACLE_INTEGRATION=1`. **Integration** API tests use `@pytest.mark.integration`; set `SKIP_INTEGRATION=1` to skip.

## Tests

From the repository root:

```bash
./scripts/setup.sh   # or: cd backend && pip install -e ".[dev]"
./scripts/test.sh
```

Tests avoid a live Oracle by default (`ORACLE_*` cleared in API tests; `@pytest.mark.oracle` skipped unless `ORACLE_INTEGRATION=1`). `tests/test_oracle_vector_syntax.py` asserts DDL contains `VECTOR(..., FLOAT32)`. `tests/test_retrieval_regression.py` covers empty hybrid results and exact-name boost ordering (mocked). CI runs **ruff**, **ruff format --check**, **mypy**, **pytest**, **evaluate_retrieval --mock-only**, and **frontend** checks (`.github/workflows/ci.yml`).

## Observability (release-oriented)

- **Structured logs:** `LOG_JSON=true` — JSON lines with `request_id` on each record when handling HTTP requests.
- **Request correlation:** Every response sets `X-Request-ID` (or honors incoming `X-Request-ID`); error JSON bodies include `request_id` when available.
- **Ingestion:** On job complete/fail, logs `ingestion_metrics` with throughput and counts.
- **Agent tools:** Each tool invocation logs `agent_tool_trace` with `duration_ms` and `request_id`.

## Known limitations

- **Oracle required** for projects, chat, memory, and ingestion; without it the UI is useful for health checks and static exploration of the app shell only.
- **Embeddings + LangChain** pull large Python dependencies; Docker images are not minimal.
- **File tree** in the API is capped (e.g. 500 paths); the Explorer paginates display client-side for large trees.
- **500 errors** return a generic message unless `APP_EXPOSE_ERROR_DETAIL=true`.
- **Stuck ingestion lock** after a crash may require manual DB intervention.

## Release checklist

1. [ ] `.env.example` matches new settings; no secrets in repo.
2. [ ] `./scripts/lint.sh` and `./scripts/test.sh` pass locally.
3. [ ] `docker compose build` succeeds; smoke `GET /api/health` and `X-Request-ID` header.
4. [ ] With Oracle: `POST /api/admin/init-schema`, create project, ingest `fixtures/sample_repo`, spot-check chat.
5. [ ] `python3 scripts/evaluate_retrieval.py --project-id <id>` for retrieval smoke (optional but recommended).
6. [ ] Version tag / changelog (if you maintain them); deploy readiness probes use `/api/health` (liveness) and `/api/ready` (readiness) as appropriate.

## Architecture (text diagram)

```mermaid
flowchart LR
  subgraph ui [React UI]
    P[Projects / Ingest SSE]
    E[Explorer Chat]
    M[Memory]
  end
  subgraph api [FastAPI]
    R[Routes + rate limit + errors]
    A[LangGraph agent + tools]
    H[Hybrid retrieval]
  end
  subgraph data [Oracle 26ai]
    T[(cs_* tables)]
    V[VECTOR index]
    X[Oracle Text]
  end
  ui --> R
  R --> A
  R --> H
  A --> H
  H --> T
  T --> V
  T --> X
```

### Backend packages

| Module | Role |
|--------|------|
| `codesherpa.config` | Env / settings |
| `codesherpa.database` | Pool, migrations, `repo` SQL |
| `codesherpa.embeddings` | CodeRankEmbed |
| `codesherpa.parsing` | Chunking + dependency extraction |
| `codesherpa.ingestion` | Walk, hash, dedupe, embed, checkpointed jobs |
| `codesherpa.retrieval` | Hybrid vector + text + exact id, RRF merge |
| `codesherpa.agent` | Classify, LangGraph agent, prompts |
| `codesherpa.memory` | Episodic + semantic orchestration |
| `codesherpa.projects` | Create project / resolve root |
| `codesherpa.main` | FastAPI routes, SSE, SlowAPI |

## Troubleshooting

| Symptom | What to check |
|---------|----------------|
| `GET /api/ready` 503 | Oracle down, migrations not at head (`cs_schema_meta.schema_version`), or index failures when `ORACLE_READINESS_REQUIRE_INDEXES=true`. |
| Hybrid search warnings in answers | Vector leg failed or Text index missing; see logs and `index_failures_json` in schema meta. |
| Ingestion stuck **running** | A crashed worker can leave `ingestion_lock=1`. Fix manually in DB or restart after clearing lock if you accept the risk. |
| Resume ingest 409 | Only **failed** jobs can be resumed; completed jobs need a new run without `resume_job_id`. |
| SSE drops mid-ingest | UI reconnects automatically; ensure proxies disable buffering (`X-Accel-Buffering: no`, `proxy_buffering off` in nginx). |
| Rate limit 429 | Raise `RATE_LIMIT_DEFAULT` or slow down automated clients. |

## Security

- No credentials in code; use `.env` or the environment only.
- `read_file` tool resolves paths under the project root and rejects escape attempts.

## License

Proprietary / your choice — add a license file if you redistribute.
