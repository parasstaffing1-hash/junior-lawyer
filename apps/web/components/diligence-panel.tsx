"use client";

import { useEffect, useState } from "react";

import {
  askDataRoom,
  createDataRoom,
  getDataRoomFlags,
  ingestDataRoomDocument,
  listDataRooms,
  refreshDataRoomFlags,
  type DataRoomQaRead,
  type DataRoomRead,
} from "@/lib/api";

export function DiligencePanel({ matterId }: { matterId: string }) {
  const [rooms, setRooms] = useState<DataRoomRead[]>([]);
  const [active, setActive] = useState<DataRoomRead | null>(null);
  const [flagsByDoc, setFlagsByDoc] = useState<Array<{ document_id: string; filename: string; findings_count: number; flags: Array<Record<string, unknown>> }>>([]);
  const [roomName, setRoomName] = useState("");
  const [filename, setFilename] = useState("");
  const [content, setContent] = useState("");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<DataRoomQaRead | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    listDataRooms(matterId)
      .then(setRooms)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Failed to load data rooms"));
  }, [matterId]);

  async function loadRoom(room: DataRoomRead) {
    setBusy("open");
    setError("");
    try {
      setActive(room);
      setFlagsByDoc((await getDataRoomFlags(room.id)).documents);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to open room");
    } finally {
      setBusy("");
    }
  }

  async function create() {
    if (!roomName.trim() || busy) return;
    setBusy("create");
    setError("");
    try {
      const room = await createDataRoom(matterId, roomName.trim());
      setRooms((rows) => [room, ...rows]);
      setRoomName("");
      await loadRoom(room);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create room");
    } finally {
      setBusy("");
    }
  }

  async function ingest() {
    if (!active || !filename.trim() || !content.trim() || busy) return;
    setBusy("ingest");
    setError("");
    try {
      await ingestDataRoomDocument(active.id, filename.trim(), content);
      setFilename("");
      setContent("");
      await loadRoom(active);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to ingest document");
    } finally {
      setBusy("");
    }
  }

  async function refreshFlags() {
    if (!active || busy) return;
    setBusy("flags");
    try {
      await refreshDataRoomFlags(active.id);
      await loadRoom(active);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to refresh flags");
    } finally {
      setBusy("");
    }
  }

  async function ask() {
    if (!active || !question.trim() || busy) return;
    setBusy("qa");
    setError("");
    try {
      setAnswer(await askDataRoom(active.id, question.trim()));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to ask the room");
    } finally {
      setBusy("");
    }
  }

  const summary = (active?.summary_json ?? {}) as Record<string, unknown>;

  return (
    <section className="card" style={{ marginTop: 18 }}>
      <div className="card-header">
        <div className="card-title">Data room</div>
        <div className="card-action">bulk diligence docs · red-flag checklist · Q&amp;A over the room</div>
      </div>

      {error ? <div className="notice-panel" style={{ marginTop: 12 }}><span>{error}</span></div> : null}

      <div style={{ display: "flex", gap: 8, marginTop: 14, alignItems: "center" }}>
        <input
          className="input"
          style={{ flex: 1 }}
          value={roomName}
          onChange={(event) => setRoomName(event.target.value)}
          placeholder="New room name — e.g. Target acquisition data room"
        />
        <button className="button primary small" type="button" onClick={() => void create()} disabled={!!busy || !roomName.trim()}>
          {busy === "create" ? "Creating…" : "Create room"}
        </button>
      </div>

      <div style={{ display: "flex", gap: 24, marginTop: 18 }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h4>Rooms ({rooms.length})</h4>
          {rooms.length ? (
            <ul className="agent-list">
              {rooms.map((room) => (
                <li key={room.id}>
                  <button className="link-button" type="button" onClick={() => void loadRoom(room)}>
                    {room.name}
                  </button>
                  <span>
                    {String((room.summary_json as Record<string, unknown>)?.document_count ?? 0)} docs ·{" "}
                    {String((room.summary_json as Record<string, unknown>)?.flag_count ?? 0)} flags
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="quiet-text">No rooms yet — create one above.</p>
          )}
        </div>

        {active ? (
          <div style={{ flex: 2, minWidth: 0 }}>
            <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 8 }}>
              <h3 style={{ flex: 1 }}>{active.name}</h3>
              <button className="button secondary small" type="button" onClick={() => void refreshFlags()} disabled={busy === "flags"}>
                {busy === "flags" ? "Scanning…" : "Re-run red flags"}
              </button>
            </div>
            <p className="quiet-text">
              {String(summary.document_count ?? 0)} documents · {String(summary.flag_count ?? 0)} findings
            </p>

            <div style={{ marginTop: 10 }}>
              <input
                className="input"
                style={{ width: "100%", marginBottom: 6 }}
                value={filename}
                onChange={(event) => setFilename(event.target.value)}
                placeholder="Filename — e.g. spa-2026.pdf"
              />
              <textarea
                className="input"
                style={{ width: "100%", minHeight: 90, fontFamily: "monospace" }}
                value={content}
                onChange={(event) => setContent(event.target.value)}
                placeholder="Paste the document text…"
              />
              <button className="button secondary small" type="button" style={{ marginTop: 6 }} onClick={() => void ingest()} disabled={!!busy || !filename.trim() || !content.trim()}>
                {busy === "ingest" ? "Adding…" : "Add document"}
              </button>
            </div>

            <div style={{ marginTop: 14 }}>
              <h4>Red flags — findings to review, not verdicts</h4>
              {flagsByDoc.length ? (
                flagsByDoc.map((entry) => (
                  <div className="authority-row" key={entry.document_id}>
                    <div>
                      <strong>{entry.filename}</strong>
                      <p className="quiet-text">{entry.findings_count} finding(s)</p>
                      {entry.flags.map((flag, i) => (
                        <p key={i}>
                          <span className={`processing-badge ${flag.kind}`}>{String(flag.kind)}</span>{" "}
                          {String(flag.label)} — {String(flag.detail)}
                        </p>
                      ))}
                    </div>
                  </div>
                ))
              ) : (
                <p className="quiet-text">No flags — add documents and re-run the scan.</p>
              )}
            </div>

            <div style={{ marginTop: 14 }}>
              <h4>Ask the room</h4>
              <div style={{ display: "flex", gap: 8 }}>
                <input
                  className="input"
                  style={{ flex: 1 }}
                  value={question}
                  onChange={(event) => setQuestion(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") void ask();
                  }}
                  placeholder='e.g. "What is the monthly salary in the employment agreement?"'
                />
                <button className="button primary small" type="button" onClick={() => void ask()} disabled={!!busy || !question.trim()}>
                  {busy === "qa" ? "Asking…" : "Ask"}
                </button>
              </div>
              {answer ? (
                <div className="notice-panel" style={{ marginTop: 10 }}>
                  <div className="pre-wrap" style={{ whiteSpace: "pre-wrap" }}>{answer.answer}</div>
                  {answer.sources.length ? (
                    <div style={{ marginTop: 8 }}>
                      {answer.sources.map((source, i) => (
                        <p key={i} className="quiet-text">
                          <strong>{source.filename}</strong> · score {source.score} — “{source.snippet}”
                        </p>
                      ))}
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          </div>
        ) : (
          <div style={{ flex: 2, minWidth: 0 }}>
            <p className="quiet-text">Open a room to add documents, review red flags, and ask questions.</p>
          </div>
        )}
      </div>
    </section>
  );
}
