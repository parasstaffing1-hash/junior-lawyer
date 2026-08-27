"use client";

import { useEffect, useState } from "react";

import {
  createRegulatoryWatch,
  listRegulatoryChanges,
  listRegulatoryWatches,
  recordRegulatoryChange,
  runRegulatoryCheck,
  updateRegulatoryChange,
  type RegulatoryChangeRead,
  type RegulatoryWatchRead,
} from "@/lib/api";

export function RegulatoryPanel({ matterId }: { matterId: string }) {
  const [watches, setWatches] = useState<RegulatoryWatchRead[]>([]);
  const [changes, setChanges] = useState<RegulatoryChangeRead[]>([]);
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [checkResult, setCheckResult] = useState("");

  async function load() {
    try {
      const [watchRows, changeRows] = await Promise.all([
        listRegulatoryWatches(matterId),
        listRegulatoryChanges(matterId),
      ]);
      setWatches(watchRows);
      setChanges(changeRows);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load regulatory data");
    }
  }

  useEffect(() => {
    Promise.all([listRegulatoryWatches(matterId), listRegulatoryChanges(matterId)])
      .then(([watchRows, changeRows]) => {
        setWatches(watchRows);
        setChanges(changeRows);
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Failed to load regulatory data"));
  }, [matterId]);

  async function createWatch() {
    if (!label.trim() || busy) return;
    setBusy("watch");
    setError("");
    try {
      await createRegulatoryWatch({ matter_id: matterId, source_kind: "statute", label: label.trim() });
      setLabel("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create watch");
    } finally {
      setBusy("");
    }
  }

  async function check() {
    setBusy("check");
    setError("");
    try {
      const result = await runRegulatoryCheck(matterId);
      setCheckResult(`${result.checked} watch(es) checked · ${result.new_changes} new change(s)`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to run check");
    } finally {
      setBusy("");
    }
  }

  async function record(watch: RegulatoryWatchRead) {
    if (busy) return;
    const summary = window.prompt("What changed?", "");
    if (!summary) return;
    setBusy("record");
    setError("");
    try {
      await recordRegulatoryChange(watch.id, { change_kind: "notification", summary });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to record change");
    } finally {
      setBusy("");
    }
  }

  async function mark(change: RegulatoryChangeRead, status: string) {
    setBusy(change.id);
    try {
      await updateRegulatoryChange(change.id, status);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update change");
    } finally {
      setBusy("");
    }
  }

  const severityClass = (severity: string) =>
    severity === "high" ? "processing-badge failed" : severity === "medium" ? "processing-badge warn" : "processing-badge";

  return (
    <section className="card" style={{ marginTop: 18 }}>
      <div className="card-header">
        <div className="card-title">Regulatory change alerts</div>
        <div className="card-action">what changed in the law the file relies on</div>
      </div>

      {error ? <div className="notice-panel" style={{ marginTop: 12 }}><span>{error}</span></div> : null}
      {checkResult ? <div className="notice-panel" style={{ marginTop: 12 }}><span>{checkResult}</span></div> : null}

      <div style={{ display: "flex", gap: 8, marginTop: 14, alignItems: "center" }}>
        <input
          className="input"
          style={{ flex: 1 }}
          value={label}
          onChange={(event) => setLabel(event.target.value)}
          placeholder="Watch label — e.g. s.138 NI Act / Limitation Act s.18"
        />
        <button className="button secondary small" type="button" onClick={() => void createWatch()}          disabled={!!busy || !label.trim()}>
          {busy === "watch" ? "Adding…" : "Add watch"}
        </button>
        <button className="button primary small" type="button" onClick={() => void check()} disabled={busy === "check"}>
          {busy === "check" ? "Checking…" : "Check for changes"}
        </button>
      </div>

      <div style={{ display: "flex", gap: 24, marginTop: 18 }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h4>Watches ({watches.length})</h4>
          {watches.length ? (
            <ul className="agent-list">
              {watches.map((watch) => (
                <li key={watch.id}>
                  <strong>{watch.label}</strong>
                  <span>
                    {watch.source_kind} · <span className={`processing-badge ${watch.status}`}>{watch.status}</span>
                    {watch.last_checked_at ? ` · checked ${watch.last_checked_at.slice(0, 10)}` : " · never checked"}
                  </span>
                  <button className="link-button" type="button" onClick={() => void record(watch)}>
                    Record change
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="quiet-text">No watches yet — add one above (amendments are picked up from the legal-data feed).</p>
          )}
        </div>

        <div style={{ flex: 2, minWidth: 0 }}>
          <h4>Changes ({changes.length})</h4>
          {changes.length ? (
            <ul className="agent-list">
              {changes.map((change) => (
                <li key={change.id}>
                  <strong>{change.summary}</strong>
                  <span className={`${severityClass(change.severity)}`}>{change.severity}</span>
                  <span>
                    {change.change_kind} · {change.detected_at.slice(0, 10)}
                  </span>
                  {change.detail_text ? <p className="quiet-text">{change.detail_text}</p> : null}
                  {change.status === "new" ? (
                    <span style={{ display: "flex", gap: 6 }}>
                      <button className="button secondary small" type="button" onClick={() => void mark(change, "seen")} disabled={busy === change.id}>
                        Mark seen
                      </button>
                      <button className="button secondary small" type="button" onClick={() => void mark(change, "dismissed")} disabled={busy === change.id}>
                        Dismiss
                      </button>
                    </span>
                  ) : (
                    <span className="quiet-text">· {change.status}</span>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <p className="quiet-text">No changes recorded. Run a check, or record a change a lawyer observed.</p>
          )}
        </div>
      </div>
    </section>
  );
}
