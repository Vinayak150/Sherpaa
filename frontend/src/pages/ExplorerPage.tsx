import { useCallback, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import * as api from "../api";

type Msg = {
  role: "user" | "assistant";
  content: string;
  citations?: api.Citation[];
  retrievalDebug?: Record<string, unknown> | null;
  /** Long assistant messages start collapsed until expanded. */
  expanded?: boolean;
};

const COLLAPSE_CHARS = 2800;
const TREE_PAGE = 200;

function isProjectRow(x: unknown): x is { id: number; name: string } {
  if (typeof x !== "object" || x === null) return false;
  const o = x as Record<string, unknown>;
  return typeof o.id === "number" && typeof o.name === "string";
}

export default function ExplorerPage() {
  const [projects, setProjects] = useState<{ id: number; name: string }[]>([]);
  const [projectId, setProjectId] = useState<number | null>(null);
  const [paths, setPaths] = useState<string[]>([]);
  const [projectsLoading, setProjectsLoading] = useState(true);
  const [pathsLoading, setPathsLoading] = useState(false);
  const [treeShowAll, setTreeShowAll] = useState(false);
  const [backendHint, setBackendHint] = useState<string | null>(null);
  const [selectedFile, setSelectedFile] = useState<string | null>(null);
  const [fileContent, setFileContent] = useState("");
  const [highlightRange, setHighlightRange] = useState<{ start: number; end: number } | null>(null);
  const codeScrollRef = useRef<HTMLDivElement>(null);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [chatError, setChatError] = useState("");
  const [followUp, setFollowUp] = useState(true);
  const [debugRetrieval, setDebugRetrieval] = useState(false);

  useEffect(() => {
    api
      .health()
      .then((h) => {
        if (h.oracle_configured === false) {
          setBackendHint(
            "Oracle is not configured — add ORACLE_* to .env to use projects, chat, and memory.",
          );
        } else if (h.oracle_reachable === false) {
          setBackendHint("Oracle is configured but not reachable — check DSN and network.");
        } else {
          setBackendHint(null);
        }
      })
      .catch(() => setBackendHint("Cannot reach the API (/api/health). Is the backend running?"));
  }, []);

  useEffect(() => {
    setProjectsLoading(true);
    api
      .listProjects()
      .then((raw) => {
        const ps = raw.filter(isProjectRow);
        setProjects(ps);
        setProjectId((prev) => {
          if (prev != null && ps.some((p) => p.id === prev)) return prev;
          return ps.length ? ps[0].id : null;
        });
      })
      .catch(() => setProjects([]))
      .finally(() => setProjectsLoading(false));
  }, []);

  useEffect(() => {
    if (!projectId) {
      setPaths([]);
      return;
    }
    setPathsLoading(true);
    api
      .getTree(projectId)
      .then((t) => setPaths(t.paths))
      .catch(() => setPaths([]))
      .finally(() => setPathsLoading(false));
  }, [projectId]);

  useEffect(() => {
    const start = highlightRange?.start;
    if (start == null || !codeScrollRef.current) return;
    const el = document.getElementById(`src-line-${start}`);
    el?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [fileContent, highlightRange]);

  const openFile = useCallback(
    async (path: string, startLine?: number | null, endLine?: number | null) => {
      if (!projectId) return;
      setSelectedFile(path);
      if (startLine != null && startLine > 0) {
        const end = endLine != null && endLine >= startLine ? endLine : startLine;
        setHighlightRange({ start: startLine, end });
      } else {
        setHighlightRange(null);
      }
      try {
        const f = await api.getFile(projectId, path);
        setFileContent(f.content);
      } catch {
        setFileContent("// Could not load file");
      }
    },
    [projectId],
  );

  const onCitationClick = (path: string, startLine?: number | null, endLine?: number | null) => {
    void openFile(path, startLine ?? null, endLine ?? null);
  };

  const send = async () => {
    if (!projectId || !input.trim()) return;
    const userMsg = input.trim();
    setInput("");
    setChatError("");
    const hist = messages.map((m) => ({ role: m.role, content: m.content }));
    setMessages((m) => [...m, { role: "user", content: userMsg }]);
    setLoading(true);
    try {
      const res = await api.chat(projectId, userMsg, hist, followUp, debugRetrieval);
      setMessages((m) => [
        ...m,
        {
          role: "assistant",
          content: res.answer,
          citations: res.citations,
          retrievalDebug: res.retrieval_debug ?? undefined,
          expanded: res.answer.length > COLLAPSE_CHARS ? false : undefined,
        },
      ]);
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setChatError(msg);
      setMessages((m) => [...m, { role: "assistant", content: `**Error:** ${msg}` }]);
    } finally {
      setLoading(false);
    }
  };

  const lines = fileContent.split("\n");
  const hlStart = highlightRange?.start ?? null;
  const hlEnd = highlightRange?.end ?? null;
  const visiblePaths = treeShowAll ? paths : paths.slice(0, TREE_PAGE);

  return (
    <div className="explorer">
      <aside className="panel">
        <div className="panel-header">Files</div>
        <div className="tree">
          {backendHint && (
            <div
              style={{
                fontSize: "0.75rem",
                color: "var(--muted)",
                marginBottom: 8,
                padding: 8,
                background: "rgba(255, 180, 80, 0.12)",
                borderRadius: 6,
              }}
            >
              {backendHint}
            </div>
          )}
          <div style={{ marginBottom: 8 }}>
            <label style={{ fontSize: "0.75rem", color: "var(--muted)" }}>Project </label>
            <select
              value={projectId ?? ""}
              onChange={(e) => setProjectId(Number(e.target.value))}
              style={{ width: "100%", marginTop: 4 }}
              disabled={projectsLoading || projects.length === 0}
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
          {projectsLoading && (
            <div style={{ fontSize: "0.8rem", color: "var(--muted)" }}>Loading projects…</div>
          )}
          {!projectsLoading && projects.length === 0 && (
            <div style={{ fontSize: "0.8rem", color: "var(--muted)" }}>
              No projects yet. Create one on the Projects page.
            </div>
          )}
          {pathsLoading && projectId != null && (
            <div style={{ fontSize: "0.8rem", color: "var(--muted)" }}>Loading file tree…</div>
          )}
          {!pathsLoading && projectId != null && paths.length === 0 && projects.length > 0 && (
            <div style={{ fontSize: "0.8rem", color: "var(--muted)" }}>
              No indexed paths — run ingestion for this project.
            </div>
          )}
          {visiblePaths.map((p) => (
            <div
              key={p}
              className={"tree-item" + (selectedFile === p ? " selected" : "")}
              onClick={() => void openFile(p)}
            >
              {p}
            </div>
          ))}
          {paths.length > TREE_PAGE && (
            <button
              type="button"
              className="secondary"
              style={{ marginTop: 8, fontSize: "0.75rem" }}
              onClick={() => setTreeShowAll((v) => !v)}
            >
              {treeShowAll ? "Show fewer paths" : `Show all ${paths.length} paths`}
            </button>
          )}
        </div>
      </aside>
      <main className="panel chat">
        <div className="panel-header">Navigation & chat</div>
        {chatError && (
          <div style={{ padding: "8px 12px", color: "salmon", fontSize: "0.85rem" }}>
            {chatError}
          </div>
        )}
        <div className="messages">
          {messages.map((m, i) => {
            const long = m.role === "assistant" && m.content.length > COLLAPSE_CHARS;
            const truncated = long && m.expanded !== true;
            const shown = truncated ? m.content.slice(0, COLLAPSE_CHARS) + "\n\n…" : m.content;
            return (
              <div key={i} className={"bubble " + m.role}>
                {m.role === "assistant" ? <ReactMarkdown>{shown}</ReactMarkdown> : m.content}
                {long && m.role === "assistant" && (
                  <button
                    type="button"
                    className="secondary"
                    style={{ marginTop: 8, fontSize: "0.75rem" }}
                    onClick={() =>
                      setMessages((arr) =>
                        arr.map((x, j) => (j === i ? { ...x, expanded: !x.expanded } : x)),
                      )
                    }
                  >
                    {truncated ? "Show full answer" : "Collapse"}
                  </button>
                )}
                {m.citations && m.citations.length > 0 && (
                  <div className="citations">
                    <div style={{ marginTop: 6 }}>Citations</div>
                    {m.citations.map((c) => (
                      <span
                        key={c.chunk_id}
                        className="citation-link"
                        role="button"
                        tabIndex={0}
                        onClick={() => onCitationClick(c.file_path, c.start_line, c.end_line)}
                        onKeyDown={(ev) =>
                          ev.key === "Enter" &&
                          onCitationClick(c.file_path, c.start_line, c.end_line)
                        }
                      >
                        {c.file_path} ({c.chunk_type}
                        {c.start_line != null && c.end_line != null
                          ? ` L${c.start_line}–${c.end_line}`
                          : c.start_line != null
                            ? ` L${c.start_line}`
                            : ""}
                        ) score {typeof c.score === "number" ? c.score.toFixed(3) : c.score}
                      </span>
                    ))}
                  </div>
                )}
                {debugRetrieval && m.retrievalDebug && m.role === "assistant" && (
                  <details style={{ marginTop: 8, fontSize: "0.7rem", opacity: 0.85 }}>
                    <summary>Retrieval debug</summary>
                    <pre style={{ overflow: "auto", maxHeight: 200 }}>
                      {JSON.stringify(m.retrievalDebug, null, 2)}
                    </pre>
                  </details>
                )}
              </div>
            );
          })}
          {loading && <div className="bubble assistant">Thinking…</div>}
        </div>
        <div className="input-row">
          <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.8rem" }}>
            <input
              type="checkbox"
              checked={followUp}
              onChange={(e) => setFollowUp(e.target.checked)}
            />
            Follow-up
          </label>
          <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.8rem" }}>
            <input
              type="checkbox"
              checked={debugRetrieval}
              onChange={(e) => setDebugRetrieval(e.target.checked)}
            />
            Debug retrieval
          </label>
          <button type="button" className="secondary" onClick={() => setMessages([])}>
            New chat
          </button>
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask about the codebase…"
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void send();
              }
            }}
          />
          <button type="button" disabled={loading} onClick={() => void send()}>
            Send
          </button>
        </div>
      </main>
      <aside className="panel code-viewer">
        <div className="panel-header">Code viewer</div>
        <div ref={codeScrollRef} style={{ overflow: "auto", maxHeight: "calc(100vh - 120px)" }}>
          {selectedFile ? (
            <>
              <div style={{ fontSize: "0.75rem", color: "var(--muted)", marginBottom: 6 }}>
                {selectedFile}
                {hlStart != null
                  ? ` — lines ${hlStart}${hlEnd != null && hlEnd !== hlStart ? `–${hlEnd}` : ""}`
                  : ""}
              </div>
              <pre style={{ margin: 0, fontSize: "0.8rem", lineHeight: 1.35 }}>
                {lines.map((line, i) => {
                  const n = i + 1;
                  const inRange =
                    hlStart != null &&
                    hlEnd != null &&
                    hlEnd >= hlStart &&
                    n >= hlStart &&
                    n <= hlEnd;
                  const active = Boolean(inRange);
                  return (
                    <div
                      key={n}
                      id={`src-line-${n}`}
                      style={{
                        background: active ? "rgba(255, 200, 100, 0.15)" : undefined,
                        display: "flex",
                        gap: 8,
                      }}
                    >
                      <span
                        style={{ color: "var(--muted)", userSelect: "none", minWidth: "2.5rem" }}
                      >
                        {n}
                      </span>
                      <span>{line || " "}</span>
                    </div>
                  );
                })}
              </pre>
            </>
          ) : (
            <pre>Select a file or citation</pre>
          )}
        </div>
      </aside>
    </div>
  );
}
