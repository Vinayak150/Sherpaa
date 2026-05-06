"""FastAPI application — Code Sherpa API."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address
from starlette.exceptions import HTTPException as StarletteHTTPException

from codesherpa.agent.runner import run_chat_turn
from codesherpa.config import get_settings
from codesherpa.database import repo
from codesherpa.database.exceptions import OracleNotConfiguredError
from codesherpa.database.schema import ensure_schema, ping_database, readiness_status
from codesherpa.ingestion.pipeline import run_ingestion_job
from codesherpa.memory.service import MemoryService
from codesherpa.models.schemas import (
    ChatRequest,
    ChatResponse,
    FileContentOut,
    IngestStartBody,
    IngestStartResponse,
    MemorySearchBody,
    ProjectCreate,
    ProjectOut,
    SemanticMemoryCreate,
    SemanticMemoryOut,
    SemanticMemoryUpdate,
    TreeOut,
)
from codesherpa.projects.service import ProjectService
from codesherpa.utils.logging import configure_logging
from codesherpa.utils.request_context import new_request_id, reset_request_id, set_request_id

configure_logging()
logger = logging.getLogger(__name__)

_settings = get_settings()
_RATE_LIMIT = _settings.rate_limit_default
limiter = Limiter(key_func=get_remote_address, headers_enabled=True)

app = FastAPI(title="Code Sherpa API", version="0.1.0")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_settings.cors_origin_list(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(SlowAPIMiddleware)


def _state_request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def _error_envelope(
    code: str, message: str, request: Request, details: Any = None
) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    rid = _state_request_id(request)
    if rid:
        err["request_id"] = rid
    if details is not None:
        err["details"] = details
    return {"error": err}


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    incoming = (
        request.headers.get("x-request-id") or request.headers.get("X-Request-ID") or ""
    ).strip()
    rid = incoming or new_request_id()
    request.state.request_id = rid
    token = set_request_id(rid)
    try:
        response = await call_next(request)
    finally:
        reset_request_id(token)
    response.headers["X-Request-ID"] = rid
    return response


@app.exception_handler(StarletteHTTPException)
async def http_exc_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    detail = exc.detail
    message = detail if isinstance(detail, str) else str(detail)
    return JSONResponse(
        status_code=exc.status_code,
        content=_error_envelope("http_error", message, request),
    )


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content=_error_envelope(
            "validation_error",
            "Invalid request body",
            request,
            details=exc.errors(),
        ),
    )


@app.exception_handler(OracleNotConfiguredError)
async def oracle_not_configured_handler(
    request: Request, exc: OracleNotConfiguredError
) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content=_error_envelope("oracle_not_configured", str(exc), request),
    )


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
    s = get_settings()
    logger.exception("Unhandled error request_id=%s", _state_request_id(request))
    if s.app_expose_error_detail:
        msg = str(exc)
    else:
        msg = "Internal server error"
    return JSONResponse(
        status_code=500,
        content=_error_envelope("internal_error", msg, request),
    )


@app.on_event("startup")
async def _startup() -> None:
    s = get_settings()
    if s.oracle_configured():
        try:
            ensure_schema(s)
        except Exception as e:  # noqa: BLE001
            logger.warning("Schema ensure on startup failed (Oracle may be down): %s", e)


@app.get("/api/health")
@limiter.exempt
def health() -> dict[str, Any]:
    s = get_settings()
    oracle_ok = False
    if s.oracle_configured():
        try:
            oracle_ok = ping_database(s)
        except Exception:  # noqa: BLE001
            oracle_ok = False
    return {
        "status": "ok",
        "oracle_configured": s.oracle_configured(),
        "oracle_reachable": oracle_ok,
        "llm_configured": s.llm_configured(),
        "local_mode": s.local_mode,
    }


@app.get("/api/ready")
@limiter.exempt
def ready(request: Request) -> JSONResponse:
    s = get_settings()
    st: dict[str, Any] = dict(readiness_status(s))
    rid = _state_request_id(request)
    if rid:
        st["request_id"] = rid
    code = 200 if st.get("ready") else 503
    return JSONResponse(content=st, status_code=code)


@app.post("/api/admin/init-schema")
def init_schema() -> dict[str, Any]:
    s = get_settings()
    if not s.oracle_configured():
        raise HTTPException(503, "Oracle is not configured")
    try:
        report = ensure_schema(s)
    except Exception as e:  # noqa: BLE001
        logger.exception("init-schema")
        raise HTTPException(500, str(e)) from e
    # Back-compat for older clients expecting tables_ok
    report = dict(report)
    report["tables_ok"] = True
    return report


@app.get("/api/projects", response_model=list[ProjectOut])
def list_projects() -> list[ProjectOut]:
    _require_oracle()
    return repo.list_projects()


@app.post("/api/projects", response_model=ProjectOut)
@limiter.limit(_RATE_LIMIT)
def create_project(request: Request, body: ProjectCreate) -> ProjectOut:  # noqa: ARG001
    _require_oracle()
    svc = ProjectService()
    try:
        pid = svc.create_project(body.name, body.source_path, body.github_url)
    except FileNotFoundError as e:
        raise HTTPException(400, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(502, str(e)) from e
    row = repo.get_project(pid)
    if not row:
        raise HTTPException(500, "Project missing after create")
    return ProjectOut.model_validate(row)


def _require_oracle() -> None:
    s = get_settings()
    if not s.oracle_configured():
        raise HTTPException(503, "Oracle is not configured")


@app.post("/api/projects/{project_id}/ingest", response_model=IngestStartResponse)
@limiter.limit(_RATE_LIMIT)
def start_ingest(
    request: Request,  # noqa: ARG001
    project_id: int,
    background_tasks: BackgroundTasks,
    body: IngestStartBody | None = None,
) -> IngestStartResponse:
    _require_oracle()
    b = body or IngestStartBody()
    if not repo.try_acquire_ingestion_lock(project_id, "api"):
        raise HTTPException(409, "Ingestion already running for this project")
    svc = ProjectService()
    try:
        root = svc.resolve_root(project_id)
    except FileNotFoundError as e:
        repo.release_ingestion_lock(project_id, "idle")
        raise HTTPException(400, str(e)) from e

    resumed = False
    if b.resume_job_id is not None:
        row = repo.get_ingestion_job(b.resume_job_id, project_id)
        if not row:
            repo.release_ingestion_lock(project_id, "idle")
            raise HTTPException(404, "Ingestion job not found for this project")
        if row["status"] != "failed":
            repo.release_ingestion_lock(project_id, "idle")
            raise HTTPException(409, "Only failed jobs can be resumed")
        if not repo.reset_ingestion_job_for_resume(b.resume_job_id, project_id):
            repo.release_ingestion_lock(project_id, "idle")
            raise HTTPException(409, "Could not resume this job")
        job_id = b.resume_job_id
        resumed = True
    else:
        job_id = repo.create_ingestion_job(project_id)

    def _job() -> None:
        try:
            run_ingestion_job(project_id, root, job_id=job_id)
        except Exception:  # noqa: BLE001
            logger.exception("ingestion background failure")

    background_tasks.add_task(_job)
    return IngestStartResponse(
        status="started", project_id=project_id, job_id=job_id, resumed=resumed
    )


@app.get("/api/projects/{project_id}/ingestion/stream")
async def ingest_stream(
    request: Request, project_id: int, job_id: int | None = Query(default=None)
) -> StreamingResponse:
    _require_oracle()
    stream_headers: dict[str, str] = {}
    rid = _state_request_id(request)
    if rid:
        stream_headers["X-Request-ID"] = rid

    async def gen():
        last_id = 0
        jid = job_id or repo.latest_ingestion_job_id(project_id)
        if jid is None:
            yield f"data: {json.dumps({'type': 'error', 'message': 'no job'})}\n\n"
            return
        idle_ticks = 0
        while idle_ticks < 120:
            evs = repo.fetch_ingestion_events_after(jid, last_id)
            if evs:
                idle_ticks = 0
                for ev in evs:
                    last_id = max(last_id, int(ev["id"]))
                    payload = {
                        "type": ev["event_type"],
                        "id": ev["id"],
                        "payload": ev.get("payload") or {},
                    }
                    yield f"data: {json.dumps(payload)}\n\n"
                    if ev["event_type"] in ("complete", "error"):
                        return
            else:
                idle_ticks += 1
            await asyncio.sleep(0.4)
        yield f"data: {json.dumps({'type': 'timeout'})}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers=stream_headers)


@app.get("/api/projects/{project_id}", response_model=ProjectOut)
def get_project(project_id: int) -> ProjectOut:
    _require_oracle()
    row = repo.get_project(project_id)
    if not row:
        raise HTTPException(404, "Project not found")
    return ProjectOut.model_validate(row)


@app.get("/api/projects/{project_id}/file", response_model=FileContentOut)
def get_file_content(project_id: int, path: str = Query(..., min_length=1)) -> FileContentOut:
    _require_oracle()
    _assert_project(project_id)
    svc = ProjectService()
    try:
        root = svc.resolve_root(project_id)
    except FileNotFoundError:
        text = repo.read_file_text_for_project(project_id, path)
        if text is None:
            raise HTTPException(404, "File not found") from None
        return FileContentOut(path=path, content=text)

    p = (Path(root) / path).resolve()
    try:
        p.relative_to(Path(root).resolve())
    except ValueError as e:
        raise HTTPException(400, "Invalid path") from e
    if not p.is_file():
        text = repo.read_file_text_for_project(project_id, path)
        if text is None:
            raise HTTPException(404, "File not found")
        return FileContentOut(path=path, content=text)
    return FileContentOut(path=path, content=p.read_text(encoding="utf-8", errors="replace"))


@app.get("/api/projects/{project_id}/tree", response_model=TreeOut)
def file_tree(project_id: int) -> TreeOut:
    _require_oracle()
    _assert_project(project_id)
    paths = repo.list_file_paths(project_id, None)
    return TreeOut(paths=paths)


def _assert_project(project_id: int) -> None:
    if not repo.get_project(project_id):
        raise HTTPException(404, "Project not found")


@app.post("/api/chat", response_model=ChatResponse)
@limiter.limit(_RATE_LIMIT)
def chat(request: Request, body: ChatRequest) -> ChatResponse:  # noqa: ARG001
    _require_oracle()
    _assert_project(body.project_id)
    result = run_chat_turn(
        body.project_id,
        body.message,
        body.conversation_history,
        follow_up_mode=body.follow_up_mode,
        debug_retrieval=body.debug_retrieval,
    )
    return ChatResponse(
        answer=result.answer,
        intent=result.intent,
        citations=list(result.citations),
        events=result.events,
        used_agent=result.used_agent,
        retrieval_debug=result.retrieval_debug,
    )


@app.post("/api/chat/stream")
@limiter.limit(_RATE_LIMIT)
async def chat_stream(request: Request, body: ChatRequest) -> StreamingResponse:  # noqa: ARG001
    _require_oracle()
    _assert_project(body.project_id)

    def gen():
        result = run_chat_turn(
            body.project_id,
            body.message,
            body.conversation_history,
            follow_up_mode=body.follow_up_mode,
            debug_retrieval=body.debug_retrieval,
        )
        for e in result.events:
            yield f"data: {json.dumps({'type': 'progress', 'event': e})}\n\n"
        yield f"data: {json.dumps({'type': 'answer', 'content': result.answer, 'intent': result.intent, 'used_agent': result.used_agent})}\n\n"
        yield f"data: {json.dumps({'type': 'citations', 'citations': [c.model_dump() for c in result.citations]})}\n\n"
        if result.retrieval_debug is not None:
            yield f"data: {json.dumps({'type': 'retrieval_debug', 'debug': result.retrieval_debug})}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    stream_headers = {}
    rid = _state_request_id(request)
    if rid:
        stream_headers["X-Request-ID"] = rid
    return StreamingResponse(gen(), media_type="text/event-stream", headers=stream_headers)


@app.get("/api/projects/{project_id}/memory/semantic", response_model=list[SemanticMemoryOut])
def list_semantic(project_id: int) -> list[SemanticMemoryOut]:
    _require_oracle()
    _assert_project(project_id)
    rows = repo.list_semantic(project_id)
    return [
        SemanticMemoryOut(
            id=r["id"],
            project_id=r["project_id"],
            content=r["content"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )
        for r in rows
    ]


@app.post("/api/projects/{project_id}/memory/semantic", response_model=SemanticMemoryOut)
def add_semantic(project_id: int, body: SemanticMemoryCreate) -> SemanticMemoryOut:
    _require_oracle()
    _assert_project(project_id)
    mem = MemoryService()
    try:
        sid = mem.add_semantic(project_id, body.content)
    except Exception as e:  # noqa: BLE001 — embedding model / dimension mismatch
        logger.warning("add semantic embedding failed: %s", e)
        raise HTTPException(
            503,
            "Embedding model unavailable or misconfigured; cannot store semantic memory with "
            "vectors. Fix embedding setup (see logs) or retry later.",
        ) from e
    row = repo.get_semantic(project_id, sid)
    if not row:
        raise HTTPException(500, "Failed to read semantic memory")
    return SemanticMemoryOut(
        id=row["id"],
        project_id=row["project_id"],
        content=row["content"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


@app.patch(
    "/api/projects/{project_id}/memory/semantic/{memory_id}", response_model=SemanticMemoryOut
)
def update_semantic(
    project_id: int, memory_id: int, body: SemanticMemoryUpdate
) -> SemanticMemoryOut:
    _require_oracle()
    _assert_project(project_id)
    from codesherpa.utils.hashing import sha256_text

    from codesherpa.embeddings.service import EmbeddingService

    try:
        emb = EmbeddingService().embed_code_texts([body.content])[0].tolist()
    except Exception as e:  # noqa: BLE001
        logger.warning("semantic patch embedding failed: %s", e)
        raise HTTPException(
            503,
            "Embedding model unavailable; cannot update semantic memory vectors. "
            "Fix embedding setup or retry later.",
        ) from e
    h = sha256_text(body.content)
    ok = repo.update_semantic(project_id, memory_id, body.content, h, emb)
    if not ok:
        raise HTTPException(404, "Memory entry not found")
    row = repo.get_semantic(project_id, memory_id)
    assert row
    return SemanticMemoryOut(
        id=row["id"],
        project_id=row["project_id"],
        content=row["content"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


@app.delete("/api/projects/{project_id}/memory/semantic/{memory_id}")
def delete_semantic(project_id: int, memory_id: int) -> dict[str, bool]:
    _require_oracle()
    _assert_project(project_id)
    ok = repo.delete_semantic(project_id, memory_id)
    if not ok:
        raise HTTPException(404, "Memory entry not found")
    return {"ok": True}


@app.post("/api/memory/search")
def memory_search(body: MemorySearchBody) -> dict[str, Any]:
    _require_oracle()
    _assert_project(body.project_id)
    mem = MemoryService()
    return mem.search_memory_hybrid(body.project_id, body.query)


@app.get("/api/projects/{project_id}/memory/episodic")
def list_episodic(project_id: int) -> list[dict[str, Any]]:
    _require_oracle()
    _assert_project(project_id)
    rows = repo.list_episodic(project_id)
    out = []
    for r in rows:
        out.append(
            {
                "id": r["id"],
                "project_id": r["project_id"],
                "query_text": r["query_text"],
                "summary": r.get("summary_clob"),
                "created_at": r["created_at"].isoformat() if r.get("created_at") else None,
            }
        )
    return out


@app.delete("/api/projects/{project_id}/memory/episodic/{entry_id}")
def delete_episodic(project_id: int, entry_id: int) -> dict[str, bool]:
    _require_oracle()
    _assert_project(project_id)
    if not repo.delete_episodic(project_id, entry_id):
        raise HTTPException(404, "Episodic entry not found")
    return {"ok": True}


@app.delete("/api/projects/{project_id}/memory/episodic")
def clear_episodic(project_id: int) -> dict[str, bool]:
    _require_oracle()
    _assert_project(project_id)
    repo.clear_episodic(project_id)
    return {"ok": True}


def main() -> None:
    import uvicorn

    s = get_settings()
    uvicorn.run(
        "codesherpa.main:app",
        host=s.api_host,
        port=s.api_port,
        reload=False,
    )


if __name__ == "__main__":
    main()
