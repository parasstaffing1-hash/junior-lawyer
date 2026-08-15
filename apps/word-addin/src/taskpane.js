/* Junior Lawyer — Word add-in task pane.
 *
 * The session bridge: the API authenticates with the `jl_session` cookie.
 * A task pane served from another origin cannot read that cookie, so the user
 * pastes the cookie value once and the client re-sends it as
 * `Authorization: Bearer <value>` — the API's require_actor accepts it as the
 * same raw session token (hashed at rest, revocable by logging out). The value
 * is stored in Office document settings so the user authenticates once per
 * document, never per command.
 */
/* global Office, Word */
"use strict";

const COMMANDS = {
  research: {
    label: "Research",
    taskType: "research_synthesis",
    prompt: (sel) =>
      `Research the point raised by the following selected text and set out the law, the authorities and what the matter file would need to prove it.\n\nSelection:\n${sel}`,
  },
  "find-authority": {
    label: "Find authority",
    taskType: "search_cases",
    prompt: (sel) =>
      `Find the authorities (statute sections and judgments) supporting the following text, with a short proposition for each.\n\nSelection:\n${sel}`,
  },
  "verify-citation": {
    label: "Verify citation",
    taskType: "verify_citation",
    prompt: (sel) =>
      `Verify every citation in the following text against the corpus. For each: correct form, whether it resolves, and the risk if it does not.\n\nText:\n${sel}`,
  },
  "find-evidence": {
    label: "Find evidence",
    taskType: "search_cases",
    prompt: (sel) =>
      `Find the evidence in the matter file that supports the following assertion, and flag what is missing.\n\nAssertion:\n${sel}`,
  },
  rewrite: {
    label: "Rewrite",
    taskType: "custom_drafting",
    prompt: (sel) =>
      `Rewrite the following passage in clear, court-appropriate English. Keep the meaning and the legal substance; improve structure and precision.\n\nPassage:\n${sel}`,
  },
  "draft-clause": {
    label: "Draft clause",
    taskType: "custom_clause",
    prompt: (sel) =>
      `Draft a clause from the following instruction:\n\n${sel}`,
  },
  "improve-argument": {
    label: "Improve argument",
    taskType: "argument_analysis",
    prompt: (sel) =>
      `Improve the following argument: sharpen the proposition, add the authority and the fact it needs, and note its weakest point.\n\nArgument:\n${sel}`,
  },
  counterargument: {
    label: "Counterargument",
    taskType: "counterargument",
    prompt: (sel) =>
      `Give the strongest counterarguments to the following passage, and how each should be answered.\n\nPassage:\n${sel}`,
  },
  "check-draft": {
    label: "Check draft",
    taskType: "document_summary",
    prompt: (sel) =>
      `Check the following draft passage for: party and date consistency, missing elements, and citation problems. List findings only.\n\nDraft:\n${sel}`,
  },
  "generate-toa": {
    label: "Generate TOA",
    taskType: "document_summary",
    prompt: (sel) =>
      `Extract every authority cited in the following text and produce a Table of Authorities with citation, point and page marker placeholders.\n\nText:\n${sel}`,
  },
  redline: {
    label: "Redline",
    taskType: "custom_drafting",
    prompt: (sel) =>
      `Propose a redlined revision of the following passage: keep unchanged text, mark deletions as [DEL:...] and insertions as [ADD:...].\n\nPassage:\n${sel}`,
  },
};

let settings = null;
let apiBase = "https://localhost:8000";
let token = "";

function $(id) {
  return document.getElementById(id);
}

function setStatus(message, ok) {
  const el = $("status");
  el.hidden = false;
  el.textContent = message;
  el.className = "status " + (ok ? "ok" : "err");
}

async function apiFetch(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (token) headers.Authorization = "Bearer " + token;
  const response = await fetch(apiBase + "/api/v1" + path, { ...options, headers });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail || body);
    } catch (_) {
      /* keep statusText */
    }
    throw new Error(`${response.status}: ${detail}`);
  }
  return response.json();
}

async function getSelection() {
  return Word.run(async (context) => {
    const range = context.document.getSelection();
    range.load("text");
    await context.sync();
    return (range.text || "").trim();
  });
}

async function insertAtCursor(text) {
  return Word.run(async (context) => {
    const range = context.document.getSelection();
    range.insertText(text, Word.InsertLocation.replace);
    await context.sync();
  });
}

async function runCommand(key) {
  const matterId = $("matter").value;
  if (!matterId) {
    setStatus("Pick a matter first.", false);
    return;
  }
  const spec = COMMANDS[key];
  let selection = "";
  try {
    selection = await getSelection();
  } catch (_) {
    selection = "";
  }
  if (!selection) {
    setStatus("Select some text in the document first — the command works on the selection.", false);
    return;
  }

  setStatus(`Running “${spec.label}” …`, true);
  try {
    const run = await apiFetch("/ai/runs", {
      method: "POST",
      body: JSON.stringify({
        matter_id: matterId,
        task_type: spec.taskType,
        query: spec.prompt(selection),
        output_language: "en",
        allow_remote: true,
      }),
    });
    const text = run.response_text || run.result_text || JSON.stringify(run);
    $("result-text").textContent = text;
    $("result").hidden = false;
    $("insert-result").dataset.command = key;
    setStatus("Done. Review it before inserting anything.", true);
  } catch (error) {
    setStatus(error.message, false);
  }
}

async function loadMatters() {
  const select = $("matter");
  select.innerHTML = '<option value="">— pick a matter —</option>';
  try {
    const matters = await apiFetch("/matters?limit=100");
    for (const matter of matters) {
      const option = document.createElement("option");
      option.value = matter.id;
      option.textContent = matter.title || matter.id;
      select.appendChild(option);
    }
    if (matters.length === 0) {
      setStatus("No matters found for this session.", true);
    }
  } catch (error) {
    setStatus(error.message, false);
  }
}

Office.onReady((info) => {
  if (info.host !== Office.HostType.Word) {
    setStatus("This add-in is built for Word.", false);
    return;
  }
  settings = Office.context.document.settings;
  apiBase = settings.get("jl.apiBase") || apiBase;
  token = settings.get("jl.sessionToken") || "";
  if (apiBase) $("api-base").value = apiBase;
  if (token) $("session-token").value = token;

  $("save-settings").addEventListener("click", async () => {
    apiBase = $("api-base").value.replace(/\/+$/, "");
    token = $("session-token").value.trim();
    settings.set("jl.apiBase", apiBase);
    settings.set("jl.sessionToken", token);
    settings.saveAsync(() => {
      if (!token) {
        setStatus("Token empty — saved anyway. Paste the jl_session cookie value to connect.", false);
        return;
      }
      setStatus("Connection saved.", true);
      $("setup").hidden = true;
      $("workspace").hidden = false;
      loadMatters();
    });
  });

  for (const button of document.querySelectorAll(".commands button")) {
    button.addEventListener("click", () => runCommand(button.dataset.command));
  }
  $("insert-result").addEventListener("click", async () => {
    try {
      await insertAtCursor($("result-text").textContent);
      setStatus("Inserted at the cursor. Verify before filing.", true);
    } catch (error) {
      setStatus(error.message, false);
    }
  });

  if (token) {
    $("setup").hidden = true;
    $("workspace").hidden = false;
    loadMatters();
  }
});
