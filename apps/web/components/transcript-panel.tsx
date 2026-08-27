"use client";

import { useEffect, useState } from "react";

import {
  createTranscript,
  createTranscriptDesignation,
  getTranscript,
  listTranscripts,
  listTranscriptDesignations,
  summarizeTranscript,
  type TranscriptDesignationRead,
  type TranscriptDetail,
  type TranscriptRead,
} from "@/lib/api";

function timestamp(ms?: number | null) {
  if (ms == null) return "—";
  const seconds = Math.floor(ms / 1000);
  const minutes = Math.floor(seconds / 60);
  return `${String(minutes).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}

export function TranscriptPanel({ matterId }: { matterId: string }) {
  const [transcripts, setTranscripts] = useState<TranscriptRead[]>([]);
  const [open, setOpen] = useState<TranscriptDetail | null>(null);
  const [designations, setDesignations] = useState<TranscriptDesignationRead[]>([]);
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [format, setFormat] = useState<"srt" | "plain">("srt");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  async function load() {
    try {
      setTranscripts(await listTranscripts(matterId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load transcripts");
    }
  }

  useEffect(() => {
    listTranscripts(matterId)
      .then(setTranscripts)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Failed to load transcripts"));
  }, [matterId]);

  async function create() {
    if (!title.trim() || !text.trim() || busy) return;
    setBusy("create");
    setError("");
    try {
      const row = await createTranscript({
        matter_id: matterId,
        title: title.trim(),
        transcript_text: text,
        format,
      });
      setTitle("");
      setText("");
      setOpen(row);
      setDesignations([]);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create transcript");
    } finally {
      setBusy("");
    }
  }

  async function openTranscript(row: TranscriptRead) {
    setBusy("open");
    setError("");
    try {
      const detail = await getTranscript(row.id);
      setOpen(detail);
      setDesignations(await listTranscriptDesignations(row.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to open transcript");
    } finally {
      setBusy("");
    }
  }

  async function summarize() {
    if (!open || busy) return;
    setBusy("summarize");
    setError("");
    try {
      const updated = await summarizeTranscript(open.id);
      setOpen(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to summarize");
    } finally {
      setBusy("");
    }
  }

  async function designate(segmentId: string) {
    if (!open || busy) return;
    setBusy("designate");
    setError("");
    try {
      const label = window.prompt("Designation label (the passage to cite):", "Key passage");
      if (!label) return;
      const reason = window.prompt("Why is this passage significant?", "");
      await createTranscriptDesignation(open.id, {
        label,
        reason: reason || null,
        segment_ids: [segmentId],
      });
      setDesignations(await listTranscriptDesignations(open.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to designate");
    } finally {
      setBusy("");
    }
  }

  const summary = (open?.summary_json ?? {}) as Record<string, unknown>;

  return (
    <section className="card" style={{ marginTop: 18 }}>
      <div className="card-header">
        <div className="card-title">Transcripts</div>
        <div className="card-action">depositions &amp; hearings · segments, summaries, designations</div>
      </div>

      {error ? <div className="notice-panel" style={{ marginTop: 12 }}><span>{error}</span></div> : null}

      <div style={{ marginTop: 14 }}>
        <input
          className="input"
          style={{ width: "100%", marginBottom: 8 }}
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          placeholder="Transcript title — e.g. Witness deposition, 12 Aug"
        />
        <textarea
          className="input"
          style={{ width: "100%", minHeight: 120, fontFamily: "monospace" }}
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder={"Paste SRT (timed segments) or plain text…\n\n1\n00:00:01,000 --> 00:00:04,000\nJUDGE: State your name for the record."}
        />
        <div style={{ display: "flex", gap: 8, marginTop: 8, alignItems: "center" }}>
          <label className="quiet-text">
            <input type="radio" checked={format === "srt"} onChange={() => setFormat("srt")} /> SRT
          </label>
          <label className="quiet-text">
            <input type="radio" checked={format === "plain"} onChange={() => setFormat("plain")} /> Plain text
          </label>
          <button className="button primary small" type="button" onClick={() => void create()}          disabled={!!busy || !title.trim() || !text.trim()}>
            {busy === "create" ? "Creating…" : "Add transcript"}
          </button>
        </div>
      </div>

      <div style={{ display: "flex", gap: 24, marginTop: 18 }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h4>On the file ({transcripts.length})</h4>
          {transcripts.length ? (
            <ul className="agent-list">
              {transcripts.map((row) => (
                <li key={row.id}>
                  <button className="link-button" type="button" onClick={() => void openTranscript(row)}>
                    {row.title}
                  </button>
                  <span>{row.speaker_count} speakers · {row.status}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="quiet-text">No transcripts yet — paste one above.</p>
          )}
        </div>

        {open ? (
          <div style={{ flex: 2, minWidth: 0 }}>
            <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 8 }}>
              <h3 style={{ flex: 1 }}>{open.title}</h3>
              <button className="button secondary small" type="button" onClick={() => void summarize()} disabled={busy === "summarize"}>
                {busy === "summarize" ? "Summarizing…" : "Summarize"}
              </button>
            </div>

            {summary.summary ? (
              <div className="notice-panel" style={{ marginBottom: 12 }}>
                <div className="pre-wrap" style={{ whiteSpace: "pre-wrap", lineHeight: 1.55 }}>
                  {String(summary.summary)}
                </div>
                <div className="quiet-text">
                  mode: {String(summary.mode ?? "—")}
                  {Array.isArray(summary.issues) && (summary.issues as Array<{ label: string; mentions: number }>).length
                    ? ` · issues: ${(summary.issues as Array<{ label: string; mentions: number }>).map((i) => `${i.label} (${i.mentions})`).join(", ")}`
                    : ""}
                </div>
              </div>
            ) : null}

            <div style={{ maxHeight: 320, overflowY: "auto" }}>
              {open.segments.map((segment) => (
                <div className="authority-row" key={`${segment.ordinal}-${segment.start_ms ?? "x"}`}>
                  <div>
                    <strong>
                      {timestamp(segment.start_ms)}–{timestamp(segment.end_ms)}
                      {segment.speaker ? ` · ${segment.speaker}` : ""}
                    </strong>
                    <p>{segment.text}</p>
                  </div>
                  <button className="button secondary small" type="button" onClick={() => void designate(segment.id ?? segment.ordinal.toString())} disabled={!segment.id}>
                    Designate
                  </button>
                </div>
              ))}
            </div>

            {designations.length ? (
              <div style={{ marginTop: 12 }}>
                <h4>Designations</h4>
                {designations.map((d) => (
                  <div className="authority-row" key={d.id}>
                    <div>
                      <strong>{d.label}</strong>
                      {d.reason ? <p>{d.reason}</p> : null}
                      <p className="quiet-text">{d.segment_ids_json.length} segment(s) · {d.status}</p>
                    </div>
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        ) : (
          <div style={{ flex: 2, minWidth: 0 }}>
            <p className="quiet-text">Select a transcript to read, summarize and designate passages.</p>
          </div>
        )}
      </div>
    </section>
  );
}
