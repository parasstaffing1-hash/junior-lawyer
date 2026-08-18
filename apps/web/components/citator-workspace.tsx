"use client";

import { useCallback, useEffect, useState } from "react";
import {
  getAuthorityHealth,
  getCitatorReviewQueue,
  getCitatorSummary,
  getJudgmentTreatments,
  reviewTreatment,
  type AuthorityHealthRead,
  type CitatorSummaryRead,
  type PendingTreatmentRead,
  type TreatmentRead,
} from "@/lib/api";
import { BookIcon, ShieldIcon } from "@/components/icons";

type Tab = "review" | "lookup";

const nice = (v: string) => v.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());

/** Health maps onto the existing status-dot vocabulary. `unknown` is grey on
 *  purpose: it means nothing has cited this case, which is neither good news
 *  nor bad news and must not be shown as either. */
const healthDot = (health: string) =>
  health === "good"
    ? "healthy"
    : health === "caution"
      ? "degraded"
      : health === "negative" || health === "overruled"
        ? "down"
        : "unknown";

const TREATMENTS = [
  "followed",
  "approved",
  "relied_on",
  "cited",
  "explained",
  "distinguished",
  "doubted",
  "not_followed",
  "overruled",
];

export function CitatorWorkspace() {
  const [tab, setTab] = useState<Tab>("review");
  const [summary, setSummary] = useState<CitatorSummaryRead | null>(null);
  const [queue, setQueue] = useState<PendingTreatmentRead[]>([]);
  const [judgmentId, setJudgmentId] = useState("");
  const [health, setHealth] = useState<AuthorityHealthRead | null>(null);
  const [treatments, setTreatments] = useState<TreatmentRead[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [correcting, setCorrecting] = useState<Record<string, string>>({});

  const refresh = useCallback(async () => {
    try {
      const [s, q] = await Promise.all([getCitatorSummary(), getCitatorReviewQueue()]);
      setSummary(s);
      setQueue(q);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to load the citator");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function decide(id: string, accepted: boolean) {
    setBusy(true);
    try {
      const corrected = correcting[id];
      await reviewTreatment(id, accepted, corrected || undefined);
      setMessage(
        accepted
          ? "Treatment confirmed. It now counts as your firm's own reading."
          : "Treatment rejected. It will not be re-derived on the next extraction run.",
      );
      await refresh();
      if (health) await lookup(health.judgment_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to record the decision");
    } finally {
      setBusy(false);
    }
  }

  async function lookup(id: string) {
    if (!id.trim()) return;
    setBusy(true);
    try {
      const [h, t] = await Promise.all([getAuthorityHealth(id.trim()), getJudgmentTreatments(id.trim())]);
      setHealth(h);
      setTreatments(t);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to load this judgment");
      setHealth(null);
      setTreatments([]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="workspace-page">
      <header className="workspace-header">
        <div>
          <div className="eyebrow">Precedent standing</div>
          <h1>Citator</h1>
          <p>
            How later courts have treated a judgment, with the paragraph each reading came from.
            Nothing here is asserted until a lawyer confirms it.
          </p>
        </div>
      </header>

      {error ? <div className="error-banner">{error}</div> : null}
      {message ? <div className="jobs-message">{message}</div> : null}

      <section className="metrics-grid">
        <div className="metric-card">
          <span>Recorded treatments</span>
          <strong>{summary?.treatments ?? 0}</strong>
          <small>{summary?.rejected ?? 0} rejected on review</small>
        </div>
        <div className="metric-card">
          <span>Confirmed by a lawyer</span>
          <strong>{summary?.verified ?? 0}</strong>
          <small>{summary?.awaiting_review ?? 0} awaiting review</small>
        </div>
        <div className="metric-card">
          <span>Overruled authorities</span>
          <strong>{summary?.authorities_by_health?.overruled ?? 0}</strong>
          <small>Flagged in the Draft Trust Score</small>
        </div>
        <div className="metric-card">
          <span>Never cited</span>
          <strong>{summary?.authorities_by_health?.unknown ?? 0}</strong>
          <small>No treatment recorded either way</small>
        </div>
      </section>

      <div className="workspace-tabs">
        {(["review", "lookup"] as Tab[]).map((t) => (
          <button className={tab === t ? "active" : ""} key={t} onClick={() => setTab(t)}>
            {t === "review" ? "Review queue" : "Check an authority"}
          </button>
        ))}
      </div>

      {tab === "review" ? (
        <div className="deployment-grid">
          <section className="premium-panel">
            <div className="panel-title-row">
              <h2>Awaiting your confirmation</h2>
              <span>{queue.length}</span>
            </div>
            {queue.map((row) => (
              <div className="deployment-env" key={row.treatment_id}>
                <div>
                  <strong>{nice(row.treatment)}</strong>
                  <small>
                    Paragraph {row.paragraph_number ?? "—"} · {row.rule_code ?? "manual"} ·
                    confidence {Math.round(row.confidence * 100)}%
                  </small>
                  <small style={{ fontStyle: "italic" }}>&ldquo;{row.evidence_quote}&rdquo;</small>
                </div>
                <div className="health-header-actions">
                  <select
                    value={correcting[row.treatment_id] ?? row.treatment}
                    onChange={(e) =>
                      setCorrecting({ ...correcting, [row.treatment_id]: e.target.value })
                    }
                  >
                    {TREATMENTS.map((t) => (
                      <option key={t} value={t}>
                        {nice(t)}
                      </option>
                    ))}
                  </select>
                  <button
                    className="primary-button"
                    disabled={busy}
                    onClick={() => void decide(row.treatment_id, true)}
                  >
                    Confirm
                  </button>
                  <button
                    className="ghost-button"
                    disabled={busy}
                    onClick={() => void decide(row.treatment_id, false)}
                  >
                    Reject
                  </button>
                </div>
              </div>
            ))}
            {!queue.length ? (
              <div className="empty-state compact">
                <div className="empty-state-title">Nothing awaiting review</div>
                <div className="empty-state-copy">
                  Run extraction on a citing judgment to populate the queue. The most consequential
                  readings — overruled, then not followed — are always shown first.
                </div>
              </div>
            ) : null}
          </section>

          <section className="premium-panel">
            <div className="deployment-secret-note">
              <ShieldIcon />
              <div>
                <strong>Your ruling is permanent.</strong>
                <p>
                  A treatment you confirm is never rewritten by a later extraction run, and one you
                  reject is never re-derived — the rejection is remembered rather than the row
                  deleted.
                </p>
              </div>
            </div>
            <div className="deployment-secret-note">
              <BookIcon />
              <div>
                <strong>Silence is not approval.</strong>
                <p>
                  A judgment nothing has cited is recorded as unknown, not good. An absence of
                  recorded treatment is not a clean bill of health.
                </p>
              </div>
            </div>
          </section>
        </div>
      ) : null}

      {tab === "lookup" ? (
        <div className="deployment-grid">
          <section className="premium-panel">
            <div className="panel-title-row">
              <h2>Can I still cite this?</h2>
            </div>
            <label>
              Judgment id
              <input
                value={judgmentId}
                onChange={(e) => setJudgmentId(e.target.value)}
                placeholder="Paste a judgment id from the corpus"
              />
            </label>
            <button
              className="primary-button"
              disabled={busy || !judgmentId.trim()}
              onClick={() => void lookup(judgmentId)}
            >
              Check standing
            </button>

            {health ? (
              <div className="deployment-env" style={{ marginTop: "1rem" }}>
                <div>
                  <strong>
                    <span className={`health-dot ${healthDot(health.health)}`} />{" "}
                    {health.case_title}
                  </strong>
                  <small>{health.neutral_citation ?? "no neutral citation recorded"}</small>
                  <small>{health.summary}</small>
                  {health.unverified_count > 0 ? (
                    <small>
                      {health.unverified_count} of {health.treatment_count} reading(s) are
                      machine-derived and unconfirmed.
                    </small>
                  ) : null}
                </div>
                <span className={`release-pill ${health.health === "good" ? "passed" : "pending"}`}>
                  {nice(health.health)}
                </span>
              </div>
            ) : null}
          </section>

          <section className="premium-panel">
            <div className="panel-title-row">
              <h2>Treatment history</h2>
              <span>{treatments.length}</span>
            </div>
            {treatments.map((t) => (
              <div className="deployment-env" key={t.treatment_id}>
                <div>
                  <strong>
                    {nice(t.treatment)} — {t.citing_case_title ?? t.citing_judgment_id}
                  </strong>
                  <small>
                    {t.citing_court ?? "court not recorded"} ·{" "}
                    {t.citing_decision_date ?? "date not recorded"} · paragraph{" "}
                    {t.paragraph_number ?? "—"}
                  </small>
                  <small style={{ fontStyle: "italic" }}>&ldquo;{t.evidence_quote}&rdquo;</small>
                </div>
                <span className={`release-pill ${t.verified ? "passed" : "pending"}`}>
                  {t.verified ? `Confirmed by ${t.verified_by}` : "Unverified"}
                </span>
              </div>
            ))}
            {!treatments.length ? (
              <div className="empty-state compact">
                <div className="empty-state-title">No treatment recorded</div>
                <div className="empty-state-copy">
                  No later judgment in the corpus has been recorded as treating this case.
                </div>
              </div>
            ) : null}
          </section>
        </div>
      ) : null}
    </main>
  );
}
