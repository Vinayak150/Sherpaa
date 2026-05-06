const BASE = "/api";

function parseJson<T>(raw: string, fallback: T): T {
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

export async function health(): Promise<Record<string, unknown>> {
  const r = await fetch(`${BASE}/health`);
  const raw = await r.text();
  if (!r.ok) throw new Error("health failed");
  const data: unknown = parseJson(raw, {});
  if (typeof data === "object" && data !== null && !Array.isArray(data)) {
    return data as Record<string, unknown>;
  }
  return {};
}

export async function listProjects(): Promise<unknown[]> {
  const r = await fetch(`${BASE}/projects`);
  const raw = await r.text();
  if (!r.ok) throw new Error(raw);
  const data = parseJson(raw, []);
  return Array.isArray(data) ? data : [];
}

export async function createProject(body: {
  name: string;
  source_path?: string;
  github_url?: string;
}) {
  const r = await fetch(`${BASE}/projects`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const raw = await r.text();
  if (!r.ok) throw new Error(raw);
  const data = parseJson(raw, {} as Record<string, unknown>);
  return data;
}

export async function startIngest(projectId: number, resumeJobId?: number) {
  const hasBody = resumeJobId != null;
  const r = await fetch(`${BASE}/projects/${projectId}/ingest`, {
    method: "POST",
    headers: hasBody ? { "Content-Type": "application/json" } : {},
    body: hasBody ? JSON.stringify({ resume_job_id: resumeJobId }) : undefined,
  });
  const raw = await r.text();
  if (!r.ok) throw new Error(raw);
  const data = parseJson(raw, {} as Record<string, unknown>);
  return data as {
    status: string;
    project_id: number;
    job_id: number;
    resumed?: boolean;
  };
}

export function ingestEventSource(projectId: number, jobId?: number) {
  const q = jobId ? `?job_id=${jobId}` : "";
  return new EventSource(`${BASE}/projects/${projectId}/ingestion/stream${q}`);
}

export async function getTree(projectId: number): Promise<{ paths: string[] }> {
  const r = await fetch(`${BASE}/projects/${projectId}/tree`);
  const raw = await r.text();
  if (!r.ok) throw new Error(raw);
  const data = parseJson(raw, {} as Record<string, unknown>);
  const paths = data.paths;
  return { paths: Array.isArray(paths) ? (paths as string[]) : [] };
}

export async function getFile(projectId: number, path: string) {
  const q = new URLSearchParams({ path });
  const r = await fetch(`${BASE}/projects/${projectId}/file?${q}`);
  const raw = await r.text();
  if (!r.ok) throw new Error(raw);
  const data = parseJson(raw, {} as Record<string, unknown>);
  return {
    path: typeof data.path === "string" ? data.path : path,
    content: typeof data.content === "string" ? data.content : "",
  };
}

export type Citation = {
  chunk_id: number;
  file_path: string;
  chunk_type: string;
  language: string | null;
  start_line: number | null;
  end_line: number | null;
  score: number;
};

export type ChatResponse = {
  answer: string;
  intent: string;
  citations: Citation[];
  events?: unknown[];
  used_agent?: boolean;
  retrieval_debug?: Record<string, unknown> | null;
};

function parseJsonSafe(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

export async function chat(
  projectId: number,
  message: string,
  history: { role: string; content: string }[],
  followUp: boolean,
  debugRetrieval = false,
): Promise<ChatResponse> {
  const r = await fetch(`${BASE}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      project_id: projectId,
      message,
      follow_up_mode: followUp,
      conversation_history: history,
      debug_retrieval: debugRetrieval,
    }),
  });
  const raw = await r.text();
  if (!r.ok) throw new Error(raw || `chat failed (${r.status})`);
  const data = parseJsonSafe(raw);
  if (!data || typeof data !== "object") {
    throw new Error("Invalid JSON from chat endpoint");
  }
  const o = data as Record<string, unknown>;
  const answer = typeof o.answer === "string" ? o.answer : "";
  const intent = typeof o.intent === "string" ? o.intent : "unknown";
  const citations = Array.isArray(o.citations) ? (o.citations as Citation[]) : [];
  return {
    answer,
    intent,
    citations,
    events: Array.isArray(o.events) ? o.events : [],
    used_agent: Boolean(o.used_agent),
    retrieval_debug: (o.retrieval_debug as Record<string, unknown> | null) ?? null,
  };
}

export async function listSemantic(projectId: number) {
  const r = await fetch(`${BASE}/projects/${projectId}/memory/semantic`);
  const raw = await r.text();
  if (!r.ok) throw new Error(raw);
  const data = parseJson(raw, []);
  return Array.isArray(data) ? data : [];
}

export async function addSemantic(projectId: number, content: string) {
  const r = await fetch(`${BASE}/projects/${projectId}/memory/semantic`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content }),
  });
  const raw = await r.text();
  if (!r.ok) throw new Error(raw);
  return parseJson(raw, {} as Record<string, unknown>);
}

export async function updateSemantic(projectId: number, id: number, content: string) {
  const r = await fetch(`${BASE}/projects/${projectId}/memory/semantic/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content }),
  });
  const raw = await r.text();
  if (!r.ok) throw new Error(raw);
  return parseJson(raw, {} as Record<string, unknown>);
}

export async function deleteSemantic(projectId: number, id: number) {
  const r = await fetch(`${BASE}/projects/${projectId}/memory/semantic/${id}`, {
    method: "DELETE",
  });
  const raw = await r.text();
  if (!r.ok) throw new Error(raw);
  return parseJson(raw, {} as Record<string, unknown>);
}

export async function listEpisodic(projectId: number) {
  const r = await fetch(`${BASE}/projects/${projectId}/memory/episodic`);
  const raw = await r.text();
  if (!r.ok) throw new Error(raw);
  const data = parseJson(raw, []);
  return Array.isArray(data) ? data : [];
}

export async function deleteEpisodic(projectId: number, id: number) {
  const r = await fetch(`${BASE}/projects/${projectId}/memory/episodic/${id}`, {
    method: "DELETE",
  });
  const raw = await r.text();
  if (!r.ok) throw new Error(raw);
  return parseJson(raw, {} as Record<string, unknown>);
}

export async function clearEpisodic(projectId: number) {
  const r = await fetch(`${BASE}/projects/${projectId}/memory/episodic`, {
    method: "DELETE",
  });
  const raw = await r.text();
  if (!r.ok) throw new Error(raw);
  return parseJson(raw, {} as Record<string, unknown>);
}

export type MemorySearchResult = {
  ranked: { id: number; score: number; content: string }[];
  keyword_hits?: number;
  vector_hits?: number;
  vector_error?: string | null;
};

export async function memorySearch(projectId: number, query: string): Promise<MemorySearchResult> {
  const r = await fetch(`${BASE}/memory/search`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ project_id: projectId, query }),
  });
  const raw = await r.text();
  if (!r.ok) throw new Error(raw);
  const fallback: MemorySearchResult = {
    ranked: [],
    keyword_hits: 0,
    vector_hits: 0,
    vector_error: null,
  };
  const data = parseJson(raw, fallback);
  if (typeof data !== "object" || data === null || Array.isArray(data)) {
    return fallback;
  }
  const o = data as Record<string, unknown>;
  const rankedRaw = Array.isArray(o.ranked) ? o.ranked : [];
  const ranked: MemorySearchResult["ranked"] = [];
  for (const item of rankedRaw) {
    if (typeof item !== "object" || item === null) continue;
    const row = item as Record<string, unknown>;
    if (
      typeof row.id !== "number" ||
      typeof row.score !== "number" ||
      typeof row.content !== "string"
    ) {
      continue;
    }
    ranked.push({ id: row.id, score: row.score, content: row.content });
  }
  return {
    ranked,
    keyword_hits: typeof o.keyword_hits === "number" ? o.keyword_hits : 0,
    vector_hits: typeof o.vector_hits === "number" ? o.vector_hits : 0,
    vector_error: o.vector_error == null ? null : String(o.vector_error),
  };
}
