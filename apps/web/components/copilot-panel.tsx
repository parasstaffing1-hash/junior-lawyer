"use client";

import { useState } from "react";

import {
  copilotChat,
  decideCopilotAction,
  type CopilotActionProposal,
  type CopilotChatResult,
} from "@/lib/api";

export function CopilotPanel({ matterId }: { matterId: string }) {
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [turn, setTurn] = useState<CopilotChatResult | null>(null);
  const [error, setError] = useState("");
  const [actionStates, setActionStates] = useState<Record<string, string>>({});

  async function ask() {
    if (!message.trim() || busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await copilotChat(matterId, message.trim());
      setTurn(result);
      setMessage("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Copilot request failed");
    } finally {
      setBusy(false);
    }
  }

  async function decide(proposal: CopilotActionProposal, approved: boolean) {
    if (!turn) return;
    setActionStates((prev) => ({ ...prev, [proposal.id]: "working" }));
    try {
      await decideCopilotAction(turn.run_id, proposal.id, approved);
      setActionStates((prev) => ({ ...prev, [proposal.id]: approved ? "executed" : "rejected" }));
    } catch (err) {
      setActionStates((prev) => ({ ...prev, [proposal.id]: `error: ${err instanceof Error ? err.message : "failed"}` }));
    }
  }

  return (
    <section className="card" style={{ marginTop: 18 }}>
      <div className="card-header">
        <div className="card-title">Practice copilot</div>
        <div className="card-action">answers from the record · actions wait for your approval</div>
      </div>

      <div style={{ display: "flex", gap: 8, marginTop: 14 }}>
        <input
          className="input"
          style={{ flex: 1 }}
          value={message}
          onChange={(event) => setMessage(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") void ask();
          }}
          placeholder='Ask about this matter — "Remind me to file the reply on 2026-09-01"'
        />
        <button className="button primary" type="button" onClick={() => void ask()} disabled={busy || !message.trim()}>
          {busy ? "Thinking…" : "Ask"}
        </button>
      </div>

      {error ? <div className="notice-panel" style={{ marginTop: 12 }}><span>{error}</span></div> : null}

      {turn ? (
        <div style={{ marginTop: 16 }}>
          <div className="pre-wrap" style={{ whiteSpace: "pre-wrap", lineHeight: 1.6 }}>
            {turn.answer}
          </div>
          {turn.mode === "deterministic" ? (
            <p className="quiet-text" style={{ marginTop: 8 }}>
              No AI provider was configured for this run — this is assembled from the matter record.
            </p>
          ) : null}

          {turn.proposed_actions.length ? (
            <div style={{ marginTop: 14 }}>
              <h4 style={{ marginBottom: 8 }}>Proposed actions — nothing has run yet</h4>
              {turn.proposed_actions.map((proposal) => {
                const state = actionStates[proposal.id] ?? proposal.status;
                return (
                  <div className="authority-row" key={proposal.id}>
                    <div>
                      <strong>{proposal.title}</strong>
                      {proposal.rationale ? <p>{proposal.rationale}</p> : null}
                      <p className="quiet-text">
                        {proposal.action_type} · {proposal.target_service} ·{" "}
                        <span className={`processing-badge ${state}`}>{state.replaceAll("_", " ")}</span>
                      </p>
                    </div>
                    {state === "pending" ? (
                      <div style={{ display: "flex", gap: 6 }}>
                        <button className="button primary small" type="button" onClick={() => void decide(proposal, true)}>
                          Approve &amp; execute
                        </button>
                        <button className="button secondary small" type="button" onClick={() => void decide(proposal, false)}>
                          Reject
                        </button>
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
