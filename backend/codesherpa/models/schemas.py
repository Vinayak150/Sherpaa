"""Pydantic models and enums — shared by API and services."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class ChunkType(str, Enum):
    function = "function"
    class_ = "class"
    module = "module"
    fallback = "fallback"


class IngestionStatus(str, Enum):
    idle = "idle"
    running = "running"
    completed = "completed"
    failed = "failed"


class QueryIntent(str, Enum):
    map_request = "map_request"
    follow_up = "follow_up"
    broad_exploration = "broad_exploration"
    specific_question = "specific_question"
    trace_request = "trace_request"
    unknown = "unknown"


class ChunkRecord(BaseModel):
    file_path: str
    language: str
    chunk_type: ChunkType
    start_char: int
    end_char: int
    start_line: int | None = None
    end_line: int | None = None
    text: str
    content_hash: str


class RetrievedChunk(BaseModel):
    chunk_id: int
    project_id: int
    file_path: str
    language: str | None
    chunk_type: str
    start_char: int
    end_char: int
    start_line: int | None = None
    end_line: int | None = None
    text: str
    vector_score: float | None = None
    text_score: float | None = None
    merged_score: float


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=512)
    source_path: str | None = Field(default=None, max_length=4000)
    github_url: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def require_source(self) -> ProjectCreate:
        if not (self.source_path and self.source_path.strip()) and not (
            self.github_url and self.github_url.strip()
        ):
            raise ValueError("Either source_path or github_url is required")
        return self


class ProjectOut(BaseModel):
    id: int
    name: str
    source_path: str | None
    github_url: str | None
    created_at: datetime
    last_ingested_at: datetime | None
    file_count: int
    chunk_count: int
    ingestion_status: str
    ingestion_lock: int


class IngestionJobOut(BaseModel):
    id: int
    project_id: int
    status: str
    message: str | None
    files_processed: int
    chunks_created: int
    failures: int
    started_at: datetime
    completed_at: datetime | None


class CitationOut(BaseModel):
    chunk_id: int
    file_path: str
    chunk_type: str
    language: str | None
    start_line: int | None
    end_line: int | None
    score: float


class ChatRequest(BaseModel):
    project_id: int
    message: str = Field(..., min_length=1, max_length=16000)
    follow_up_mode: bool = True
    conversation_history: list[dict[str, str]] = Field(default_factory=list)
    debug_retrieval: bool = False


class ChatResponse(BaseModel):
    answer: str
    intent: str
    citations: list[CitationOut] = Field(default_factory=list)
    events: list[dict[str, Any]] = Field(default_factory=list)
    used_agent: bool = False
    retrieval_debug: dict[str, Any] | None = None


class FileContentOut(BaseModel):
    path: str
    content: str


class TreeOut(BaseModel):
    paths: list[str]


class MemorySearchBody(BaseModel):
    project_id: int
    query: str = Field(..., min_length=1)


class IngestStartBody(BaseModel):
    """Optional JSON body for POST /ingest (empty body is allowed)."""

    resume_job_id: int | None = None


class IngestStartResponse(BaseModel):
    status: str
    project_id: int
    job_id: int
    resumed: bool = False


class ChatResponseChunk(BaseModel):
    """Streaming / final assistant payload fragment."""

    type: str  # token | citation | progress | done | error
    content: str | None = None
    citations: list[CitationOut] | None = None
    intent: str | None = None
    meta: dict[str, Any] | None = None


class SemanticMemoryCreate(BaseModel):
    content: str = Field(..., min_length=1, max_length=32000)


class SemanticMemoryUpdate(BaseModel):
    content: str = Field(..., min_length=1, max_length=32000)


class SemanticMemoryOut(BaseModel):
    id: int
    project_id: int
    content: str
    created_at: datetime
    updated_at: datetime


class EpisodicMemoryOut(BaseModel):
    id: int
    project_id: int
    query_text: str
    summary: str | None
    created_at: datetime
