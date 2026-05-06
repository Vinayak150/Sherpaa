import { useEffect, useRef, useState } from "react";
import * as api from "../api";

function isProjectRow(x: unknown): x is Record<string, unknown> & { id: number; name: string } {
  if (typeof x !== "object" || x === null) return false;
  const o = x as Record<string, unknown>;
  return typeof o.id === "number" && typeof o.name === "string";
}

function connectIngestSse(
  projectId: number,
  jobId: number,
  onLine: (line: string) => void,
  onDone: () => void,
) {
  const maxAttempts = 6;
  let attempt = 0;
  let es: EventSource | null = null;
  let closed = false;
  let finished = false;

  const cleanup = () => {
    if (es) {
      es.close();
      es = null;
    }
  };

  const scheduleReconnect = () => {
    if (closed) return;
    attempt += 1;
    if (attempt >= maxAttempts) {
      onLine("SSE: giving up after reconnect failures");
      onDone();
      return;
    }
    const delay = Math.min(8000, 400 * 2 ** attempt);
    onLine(`SSE: reconnecting in ${delay}ms (attempt ${attempt}/${maxAttempts})…`);
    setTimeout(() => {
      if (!closed) open();
    }, delay);
  };

  const open = () => {
    cleanup();
    es = api.ingestEventSource(projectId, jobId);
    es.onmessage = (ev) => {
      try {
        const d = JSON.parse(ev.data);
        onLine(`${d.type} ${JSON.stringify(d.payload || {})}`);
        if (d.type === "complete" || d.type === "error" || d.type === "timeout") {
          finished = true;
          cleanup();
          onDone();
        }
      } catch {
        onLine(ev.data);
      }
    };
    es.onerror = () => {
      if (finished || closed) return;
      cleanup();
      scheduleReconnect();
    };
  };

  open();

  return () => {
    closed = true;
    cleanup();
  };
}

export default function ProjectsPage() {
  const [projects, setProjects] = useState<any[]>([]);
  const [name, setName] = useState("");
  const [sourcePath, setSourcePath] = useState("");
  const [githubUrl, setGithubUrl] = useState("");
  const [resumeJobId, setResumeJobId] = useState("");
  const [logs, setLogs] = useState<string[]>([]);
  const [err, setErr] = useState("");
  const sseStopRef = useRef<(() => void) | null>(null);

  const refresh = () =>
    api
      .listProjects()
      .then((raw) => setProjects(raw.filter(isProjectRow)))
      .catch((e) => setErr(String(e)));

  useEffect(() => {
    void refresh();
    return () => {
      sseStopRef.current?.();
    };
  }, []);

  const appendLog = (line: string) => setLogs((l) => [...l, line]);

  const create = async () => {
    setErr("");
    try {
      const body: { name: string; source_path?: string; github_url?: string } = { name };
      if (githubUrl.trim()) body.github_url = githubUrl.trim();
      else body.source_path = sourcePath.trim();
      await api.createProject(body);
      setName("");
      setSourcePath("");
      setGithubUrl("");
      await refresh();
    } catch (e) {
      setErr(String(e));
    }
  };

  const ingest = async (id: number) => {
    setErr("");
    sseStopRef.current?.();
    sseStopRef.current = null;
    try {
      const trimmed = resumeJobId.trim();
      const parsed = trimmed ? parseInt(trimmed, 10) : NaN;
      const rid = trimmed && Number.isFinite(parsed) ? parsed : undefined;
      const res = await api.startIngest(id, rid);
      const jobId = res.job_id as number;
      appendLog(`Ingest started job=${jobId} project=${id} resumed=${Boolean(res.resumed)}`);
      sseStopRef.current = connectIngestSse(id, jobId, appendLog, () => {
        sseStopRef.current = null;
        void refresh();
      });
    } catch (e) {
      setErr(String(e));
    }
  };

  return (
    <div className="page">
      <h1>Projects</h1>
      <div className="card">
        <h3 style={{ marginTop: 0 }}>Create project</h3>
        <div className="form-row">
          <label>Name</label>
          <input value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="form-row">
          <label>Local source path</label>
          <input
            value={sourcePath}
            onChange={(e) => setSourcePath(e.target.value)}
            placeholder="/path/to/repo"
          />
        </div>
        <div className="form-row">
          <label>Or GitHub URL</label>
          <input
            value={githubUrl}
            onChange={(e) => setGithubUrl(e.target.value)}
            placeholder="https://github.com/org/repo.git"
          />
        </div>
        <button type="button" onClick={() => void create()}>
          Create
        </button>
      </div>
      <div className="card">
        <h3 style={{ marginTop: 0 }}>Resume failed ingestion (optional)</h3>
        <div className="form-row">
          <label>Job id</label>
          <input
            value={resumeJobId}
            onChange={(e) => setResumeJobId(e.target.value)}
            placeholder="Leave empty for new job"
          />
        </div>
      </div>
      {err && <p style={{ color: "salmon" }}>{err}</p>}
      {projects.map((p) => (
        <div key={p.id} className="card">
          <strong>{p.name}</strong> (id {p.id})
          <div style={{ fontSize: "0.85rem", color: "var(--muted)" }}>
            {p.source_path || p.github_url}
          </div>
          <div style={{ marginTop: 8 }}>
            status: {p.ingestion_status} files: {p.file_count} chunks: {p.chunk_count}
          </div>
          <button type="button" style={{ marginTop: 8 }} onClick={() => void ingest(p.id)}>
            Ingest / re-ingest
          </button>
        </div>
      ))}
      <div className="card">
        <h3 style={{ marginTop: 0 }}>Ingestion log</h3>
        <div style={{ maxHeight: 240, overflow: "auto" }}>
          {logs.map((l, i) => (
            <div key={i} className="log-line">
              {l}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
