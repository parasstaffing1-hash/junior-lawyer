# Junior Lawyer — Word add-in

The Word-side of Junior Lawyer: draft, research, verify citations and redline
inside Word, against the same API the web app uses. Static scaffold — no build
step — so it can be sideloaded as-is.

## Layout

```
manifest.xml            Office add-in manifest (sideload with this file)
src/taskpane.html       Task pane shell: connection, matter picker, commands
src/taskpane.js         Client: session bridge, API calls, insert-at-cursor
src/commands.html/js    Ribbon function file (opens the task pane)
src/office.css          Pane styling
```

## Session bridge (how auth works)

The API authenticates with the `jl_session` cookie. A task pane served from
another origin cannot read that cookie, so the pane uses a bearer bridge:

1. In the browser where you are logged in to Junior Lawyer, copy the
   `jl_session` cookie value (DevTools → Application → Cookies).
2. Paste it into the pane's **Session token** field once. It is stored in
   Office document settings — per document, not per command.
3. Every API call re-sends it as `Authorization: Bearer <value>`. The API's
   `require_actor` accepts the bearer token as the same raw session token:
   hashed at rest, revoked by logging out, no separate token store.

The bridge is intentionally minimal. A device-code flow (the plan's
alternative) is the right replacement before any external distribution.

## Sideload (dev loop)

Office requires HTTPS for add-in pages. Point the manifest's URLs at a local
HTTPS origin (`https://localhost:3001` by default) and serve the folder:

```bash
# One-time: a local self-signed cert
npx office-addin-dev-certs install

# Serve the folder over HTTPS (any static server works)
npx http-server apps/word-addin -S -C ~/.office-addin-dev-certs/ca.crt \
  -K ~/.office-addin-dev-certs/ca.key -p 3001

# Sideload: Word → Home → Add-ins → My Add-ins → Add from file → manifest.xml
```

The API's CORS allow-list already includes `https://localhost:3001`; the API
must run on `http://localhost:8000` (set the pane's API base URL to match).

## Commands

All commands operate on the current selection and insert the result at the
cursor only when you press **Insert at cursor** — nothing is written to the
document automatically.

| Command | Task type | What it does |
| --- | --- | --- |
| Research | research_synthesis | Law + authorities for the selection |
| Find authority | search_cases | Statute/judgment support with propositions |
| Verify citation | verify_citation | Corpus check for every citation |
| Find evidence | search_cases | Supporting evidence in the matter file |
| Rewrite | custom_drafting | Court-appropriate rewrite |
| Draft clause | custom_clause | Clause from an instruction |
| Improve argument | argument_analysis | Sharpened argument + weakest point |
| Counterargument | counterargument | Adverse arguments + answers |
| Check draft | document_summary | Consistency, missing elements, citations |
| Generate TOA | document_summary | Table of Authorities extraction |
| Redline | custom_drafting | [DEL:…]/[ADD:…] marked revision |

## Packaging (AppSource / enterprise)

- Replace every `https://localhost:3001` URL in `manifest.xml` with the
  deployed origin (and add it to the API's CORS allow-list).
- Replace the placeholder icon URLs with real icons (`assets/icon-{16,32,64,80}.png`).
- Replace the placeholder `Id` GUID with a fresh one per product.
- Replace the bearer bridge with a device-code flow before external users.
- Validate the manifest: `npx office-addin-manifest validate manifest.xml`.
