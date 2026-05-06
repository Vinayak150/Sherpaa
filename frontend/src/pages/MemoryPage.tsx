import { useCallback, useEffect, useState } from "react";
import * as api from "../api";

function isProjectRow(x: unknown): x is { id: number; name: string } {
  if (typeof x !== "object" || x === null) return false;
  const o = x as Record<string, unknown>;
  return typeof o.id === "number" && typeof o.name === "string";
}

export default function MemoryPage() {
  const [projects, setProjects] = useState<{ id: number; name: string }[]>([]);
  const [projectId, setProjectId] = useState<number | null>(null);
  const [projectsLoading, setProjectsLoading] = useState(true);
  const [listsLoading, setListsLoading] = useState(false);
  const [searchBusy, setSearchBusy] = useState(false);
  const [semantic, setSemantic] = useState<any[]>([]);
  const [episodic, setEpisodic] = useState<any[]>([]);
  const [newContent, setNewContent] = useState("");
  const [searchQ, setSearchQ] = useState("");
  const [searchRes, setSearchRes] = useState<any>(null);
  const [editId, setEditId] = useState<number | null>(null);
  const [editText, setEditText] = useState("");
  const [confirmClear, setConfirmClear] = useState(false);
  const [err, setErr] = useState("");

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

  const load = useCallback(async () => {
    if (!projectId) return;
    setErr("");
    setListsLoading(true);
    try {
      const [sem, epi] = await Promise.all([
        api.listSemantic(projectId),
        api.listEpisodic(projectId),
      ]);
      setSemantic(Array.isArray(sem) ? sem : []);
      setEpisodic(Array.isArray(epi) ? epi : []);
    } catch (e) {
      setErr(String(e));
    } finally {
      setListsLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  const addSemantic = async () => {
    if (!projectId || !newContent.trim()) return;
    try {
      await api.addSemantic(projectId, newContent.trim());
      setNewContent("");
      await load();
    } catch (e) {
      setErr(String(e));
    }
  };

  const saveEdit = async () => {
    if (!projectId || editId == null) return;
    try {
      await api.updateSemantic(projectId, editId, editText);
      setEditId(null);
      await load();
    } catch (e) {
      setErr(String(e));
    }
  };

  const delSemantic = async (id: number) => {
    if (!projectId || !confirm(`Delete semantic memory ${id}?`)) return;
    try {
      await api.deleteSemantic(projectId, id);
      await load();
    } catch (e) {
      setErr(String(e));
    }
  };

  const delEpisodic = async (id: number) => {
    if (!projectId || !confirm(`Delete episodic entry ${id}?`)) return;
    try {
      await api.deleteEpisodic(projectId, id);
      await load();
    } catch (e) {
      setErr(String(e));
    }
  };

  const clearEpisodic = async () => {
    if (!projectId || !confirmClear) {
      setConfirmClear(true);
      return;
    }
    try {
      await api.clearEpisodic(projectId);
      setConfirmClear(false);
      await load();
    } catch (e) {
      setErr(String(e));
    }
  };

  const runSearch = async () => {
    if (!projectId || !searchQ.trim()) return;
    setSearchBusy(true);
    setErr("");
    try {
      const r = await api.memorySearch(projectId, searchQ.trim());
      setSearchRes(r && typeof r === "object" ? r : { raw: r });
    } catch (e) {
      setErr(String(e));
      setSearchRes(null);
    } finally {
      setSearchBusy(false);
    }
  };

  return (
    <div className="page">
      <h1>Memory</h1>
      <div className="form-row" style={{ maxWidth: 360 }}>
        <label>Project</label>
        <select
          value={projectId ?? ""}
          onChange={(e) => setProjectId(Number(e.target.value))}
          disabled={projectsLoading || projects.length === 0}
        >
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </div>
      {projectsLoading && <p style={{ color: "var(--muted)" }}>Loading projects…</p>}
      {!projectsLoading && projects.length === 0 && (
        <p style={{ color: "var(--muted)" }}>No projects — create one on the Projects page.</p>
      )}
      {err && <p style={{ color: "salmon" }}>{err}</p>}

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Search (keyword + vector on semantic)</h3>
        <div className="input-row" style={{ border: "none", padding: 0 }}>
          <input
            value={searchQ}
            onChange={(e) => setSearchQ(e.target.value)}
            placeholder="Search…"
            style={{ flex: 1 }}
          />
          <button
            type="button"
            disabled={searchBusy || !projectId}
            onClick={() => void runSearch()}
          >
            {searchBusy ? "Searching…" : "Search"}
          </button>
        </div>
        {searchRes && (
          <pre style={{ fontSize: "0.75rem", overflow: "auto" }}>
            {JSON.stringify(searchRes, null, 2)}
          </pre>
        )}
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Semantic memory</h3>
        {listsLoading && (
          <p style={{ fontSize: "0.85rem", color: "var(--muted)" }}>Loading semantic entries…</p>
        )}
        <div className="form-row">
          <textarea
            value={newContent}
            onChange={(e) => setNewContent(e.target.value)}
            placeholder="Add project context…"
            rows={3}
          />
        </div>
        <button type="button" onClick={() => void addSemantic()} disabled={!projectId}>
          Add
        </button>
        {!listsLoading && semantic.length === 0 && projectId != null && (
          <p style={{ fontSize: "0.85rem", color: "var(--muted)", marginTop: 8 }}>
            No semantic notes yet.
          </p>
        )}
        {semantic.map((s) => (
          <div
            key={s.id}
            style={{ marginTop: 12, borderTop: "1px solid var(--border)", paddingTop: 8 }}
          >
            {editId === s.id ? (
              <>
                <textarea value={editText} onChange={(e) => setEditText(e.target.value)} rows={4} />
                <button type="button" onClick={() => void saveEdit()}>
                  Save
                </button>
                <button type="button" className="secondary" onClick={() => setEditId(null)}>
                  Cancel
                </button>
              </>
            ) : (
              <>
                <div style={{ whiteSpace: "pre-wrap", fontSize: "0.9rem" }}>{s.content}</div>
                <div style={{ fontSize: "0.75rem", color: "var(--muted)" }}>
                  {String(s.updated_at)}
                </div>
                <button
                  type="button"
                  className="secondary"
                  style={{ marginTop: 6 }}
                  onClick={() => {
                    setEditId(s.id);
                    setEditText(s.content);
                  }}
                >
                  Edit
                </button>
                <button
                  type="button"
                  className="secondary"
                  style={{ marginTop: 6, marginLeft: 8 }}
                  onClick={() => void delSemantic(s.id)}
                >
                  Delete
                </button>
              </>
            )}
          </div>
        ))}
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Episodic memory</h3>
        <button type="button" className="secondary" onClick={() => void clearEpisodic()}>
          {confirmClear ? "Confirm clear all episodic" : "Clear all episodic"}
        </button>
        {!listsLoading && episodic.length === 0 && projectId != null && (
          <p style={{ fontSize: "0.85rem", color: "var(--muted)", marginTop: 8 }}>
            No episodic history yet.
          </p>
        )}
        {episodic.map((e) => (
          <div
            key={e.id}
            style={{ marginTop: 12, borderTop: "1px solid var(--border)", paddingTop: 8 }}
          >
            <div style={{ fontSize: "0.8rem", color: "var(--muted)" }}>{e.created_at}</div>
            <div>
              <strong>Q:</strong> {e.query_text}
            </div>
            <div style={{ whiteSpace: "pre-wrap", fontSize: "0.85rem" }}>{e.summary}</div>
            <button type="button" className="secondary" onClick={() => void delEpisodic(e.id)}>
              Delete
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
