# Learners' own Notion through Notion MCP: connection, token storage, and tool policy — Design

- Date: 2026-12-18
- Status: draft for PO review
- Ticket: #375 (milestone M6 Launch (R2))
- PRD: §9.3 (identity propagation), §9.10 (risks), §11 (security, privacy); ADR 0007 (token on every hop, runtime context only), ADR 0013 (secrets in Secrets Manager), ADR 0018 (guardrail layering)
- Depends on: US-7 Lesson Note (#16) for the send step

## 1. Why

Learners keep their study notes in Notion next to their other work. They want to:

1. send a Lesson Note to **their own** Notion, and
2. bring an existing Notion page into Smart Tutor to discuss it.

Each learner signs in with their own Notion account, never a Smart Tutor account. This design settles how Smart Tutor connects to Notion, how it keeps each learner's Notion token safe, and how it limits what the agent may do in a learner's Notion. The discussion experience for a Notion page (how it is shown, how it is cited) is a later design.

## 2. Goals, non-goals, anti-goals

**Goals**
- A learner connects one Notion workspace, sees which one is connected, picks the page that lessons go under, and disconnects.
- Notion tokens never leave the API except to Notion itself and, as the access token only, to the agent for one request.
- The agent reaches Notion only through **fixed graph steps**. Every Notion call passes a **deny-by-default Cedar policy** before it is sent.
- Native cloud and on-premise run the same code, policies, and storage.

**What this build delivers.** Connect, verify the lesson parent page, publish, and disconnect, plus the shared Notion gateway and policy.
- **Step F** (§5.7), bringing a page into an ask, is designed here only as far as the gateway and the policy go.
  - Its ask-graph node, where the selected page is stored, its citation format, and its effect on declines (`no_documents`, `limited`, the topic check) ship with the later discussion design.
  - Until then, the policy's `discuss` branch exists and is tested, but nothing calls it.

**Non-goals**
- Lesson Notes themselves (US-7, #16).
- The discussion UX and citation format for Notion pages, and step F's integration into the ask graph.
- Searching or browsing Notion from Smart Tutor. Learners choose a page by pasting its link.
- Several Notion workspaces per learner.
- Importing Notion pages into the library as documents.

**Anti-goals** (failures even if the feature works)
- The model chooses a Notion tool, a page id, or a parent page.
- A Notion token reaches a prompt, graph state, a trace, a log line, an error message, or the browser.
- One learner's request reaches another learner's Notion.
- A Notion outage, a revoked connection, or a changed Notion tool list breaks ordinary questions.

## 3. Constraints (facts this design rests on)

From Notion's MCP client guide and live metadata, read 2026-12-18:
- **Server:** `https://mcp.notion.com/mcp`, labelled "Notion MCP (Beta)". Authorization server and issuer: `https://mcp.notion.com`, with endpoints `/authorize`, `/token`, `/register` and `/introspect`. The revocation endpoint is advertised at `/token`. The only scope is `default`.
- **Registration:** Notion accepts pre-registered clients, Client ID Metadata Documents (CIMD, `client_id_metadata_document_supported: true`), and Dynamic Client Registration (DCR). The MCP spec deprecated DCR as of protocol `2026-07-28` and recommends CIMD. Notion warns that registering again orphans earlier grants.
- **Authorization request:** PKCE with S256 is mandatory. The `resource=https://mcp.notion.com/mcp` parameter goes on both the authorize and token requests. Clients check `state` and the returned `iss`.
- **Token lifetimes:**
  - Access token: about 8 hours (read `expires_in`).
  - Refresh token: at most 180 days. It **rotates on every refresh**, and at most the current and previous ones are valid.
- **Refresh rules:**
  - Replaying a rotated-out refresh token after a short grace **revokes the whole grant**.
  - Notion says to never refresh one grant from several processes at once.
  - `invalid_grant` is terminal: the learner must reconnect.
- **What to store:** the identity fields (`user_id`, `workspace_id`, `workspace_name`, `bot_id`) come only from the first code exchange, so they must be stored then.
- **Scope of the token:**
  - It works only with Notion MCP, not the REST API.
  - It carries **all** the learner's Notion access. Notion has no read-only or per-page scope.
  - Workspace guests cannot connect.
  - Enterprise admins can restrict which MCP clients members may use.
  - Disconnecting the app, "Log out of all devices", or a Notion password change revokes it.
- **Tools:** about 60, including delete, move, and Notion's own agent sessions. The list varies by plan and connection and has changed over time.
- **Rate limits:** about 180 requests per minute per connection, plus an unpublished budget per workspace.
- **MCP spec on tool annotations:** clients MUST treat them as untrusted.

From this repo:
- The agent graph has no tool-calling step. Per the PRD, "retrieval is never a model decision".
- The agent carries the Keycloak token only in LangGraph runtime context (ADR 0007).
- The API is the only app service that reads its own secrets through External Secrets (cloud) or the root-only env file (on-premise).
- Learner text may leave the process only to Bedrock and Langfuse today (ADR 0018). This feature adds Notion, only on an explicit learner action.

## 4. Approaches

**How the agent reaches Notion.**
- A. A classic Notion OAuth app called from the API's REST client.
- B. Connect afresh for every send and store nothing.
- C. Notion's hosted MCP server, used by the agent.

**Chosen: C** (PO), because learners also want to bring existing pages in for discussion. A could also read pages but was not chosen. B fails the "notes live alongside their work" goal: the learner would reconnect on every send.

**How tokens are stored.**
- S1. AES-GCM under an AWS KMS key created by CDK.
- S2. AES-GCM under a key kept in Secrets Manager.
- S3. AgentCore Identity token vault.

**Chosen: S2** (PO), for simplicity. S1 keeps the key out of process memory, at about $1 a month and an extra KMS call per decrypt. S3 is AWS-only and unproven with Notion's CIMD clients.

**How tool calls are limited.**
- P1. An allowlist written as code.
- P2. Cedar policies checked in process with `cedarpy`.
- P3. AgentCore Gateway with Policy.
- OPA was also considered.

**Chosen: P2, Cedar with `cedarpy`** (PO). It runs in process in both modes with no extra service. Cedar's principal/action/resource model fits this rule. The policies could later move to AgentCore Policy, which also uses Cedar.
- OPA's Python path is either a sidecar, which is one more container in each mode, or unofficial or experimental in-process bindings (`regorus` wheels from third parties, `regopy`).
- P3 has no on-premise equivalent.

**Who decides which Notion call happens.**
- Fixed graph steps, or
- tools the model calls, gated by LangChain's human-in-the-loop middleware.

**Chosen: fixed steps** (PO). With fixed steps, the model never sees a Notion tool or page id. The learner's own click is the approval, so no paused answers and no checkpointer are needed.

## 5. Design

### 5.1 Who does what

```
Browser ──Bearer (Keycloak)──▶ API ──Bearer + X-Notion-Authorization──▶ Agent ──Bearer (Notion)──▶ mcp.notion.com
                               │  OAuth client, token store,               │  Notion MCP client,
                               │  refresh under row lock,                  │  fixed steps,
                               │  encryption key (only here)               │  Cedar policy on every call
                               ▼
                           Postgres: notion_connections (ciphertext only)
```

- **API:** runs the OAuth flow, owns the `notion_connections` table, holds the encryption key, refreshes tokens, and decides which page a request may touch.
- **Agent:** the only service that talks to Notion MCP. It receives one access token per request, in runtime context, and never a refresh token. Every call passes the Cedar policy.
- **Web:** shows the connection state and never sees a Notion token.

Module placement *(my call; the structure spec gets updated)*:
- `accounts` owns `NotionConnection`, its repository, the token cipher, and the connect, refresh and disconnect services.
- `tutoring` owns the Notion MCP adapter, the `ToolPolicy` port with its Cedar adapter, and the fetch step.
- `learning` owns "send a Lesson Note".

### 5.2 Smart Tutor's client identity

- **Deployed (both modes):** CIMD.
  - The API serves `GET /api/notion/client-metadata.json` without authentication.
  - `client_id` is that HTTPS URL, and `client_name` is `Smart Tutor`.
  - `redirect_uris` is `["<public URL>/api/notion/callback"]`.
  - `grant_types` is `authorization_code` and `refresh_token`; `response_types` is `code`.
  - `token_endpoint_auth_method` is `none`, so there is no client secret to store.
  - A new public URL (custom domain) is a new client identity, so existing connections must reconnect. The runbook says so.
- **Local development:** Notion cannot fetch a `localhost` metadata document, so local runs use DCR *(my call)*.
  - The API registers once per issuer and stores the result in `notion_client_registrations` (issuer, client_id).
  - A setting selects the mode: `notion_client_registration = cimd | dcr`. Its default is `cimd`, and `.env.example` sets `dcr`.
  - Whether Notion accepts an `http://localhost` redirect URI is not documented. The spike verifies it (§7, item 1).
  - **If Notion refuses localhost** *(my call)*: drop DCR and the `notion_client_registrations` table. Developers run a tunnel (for example a Cloudflare quick tunnel) to the local API and use CIMD with the tunnel's HTTPS URL, which the README documents. Automated tests never reach Notion; they use a fake MCP server and a fake token endpoint.
- **On-premise address:** the public URL is the DuckDNS name, or `<Elastic IP>.sslip.io`. The Elastic IP is a resource of the Host stack, so it survives replacing the VM. Only recreating the Host stack or changing the domain changes the client identity, which the runbook states.

### 5.3 Connecting

1. **Web.** The learner clicks **Connect Notion** in Settings. The web app calls `POST /api/notion/connect` with its Keycloak bearer.
2. **API: start the attempt.**
   - Discover the authorization server metadata and cache it.
   - Create a random `state` (32 bytes) and a PKCE verifier.
   - Store `notion_oauth_attempts(state_sha256, owner_id, code_verifier_ct, expires_at = now + 10 min)`; the verifier is encrypted as in §5.4.
   - Set an `HttpOnly; Secure; SameSite=Lax; Path=/api/notion/callback` cookie holding a nonce whose hash is stored on the attempt.
   - Return `{authorize_url}`. The URL carries `client_id`, `redirect_uri`, `code_challenge` (S256), `state`, `scope=default`, and `resource=https://mcp.notion.com/mcp`.
3. **Browser.** It navigates to the URL at the top level, and the learner consents in Notion.
4. **API: `GET /api/notion/callback`.** This is a browser navigation, so it carries no Keycloak bearer.
   - Look up the attempt by `state`'s hash, delete it (single use), and reject it if expired.
   - Require the cookie nonce to match. This stops an attacker from getting a victim to finish the attacker's flow, which would attach the victim's Notion to the attacker's account.
   - Require `iss == https://mcp.notion.com`.
   - Exchange the code at `/token` with `code_verifier`, `redirect_uri`, `client_id` and `resource`.
   - Upsert the learner's `notion_connections` row with the encrypted tokens and the identity fields. If a previous connection existed, revoke it after the commit.
   - Redirect to `/settings?notion=connected`. On `error=access_denied`, an Enterprise block, or any failure, redirect to `?notion=failed&reason=<code>`, never echoing Notion's error text.
5. **Lesson parent page.** The learner pastes the link of the page that lessons should go under. `PUT /api/notion/connection/lesson-parent {page_url}`:
   - parses the 32-hex page id,
   - asks the agent to fetch it (step V in §5.7), and
   - stores the id and title only if the fetch succeeds.

### 5.4 Storing tokens (S2)

**Table `notion_connections`** (one row per learner, primary key `owner_id` = Keycloak `sub`):
- Identity: `notion_user_id`, `workspace_id`, `workspace_name`, `bot_id`.
- Tokens: `access_token_ct`, `refresh_token_ct` (bytea), `access_expires_at`.
- Lesson parent: `lesson_parent_page_id`, `lesson_parent_title`.
- `status` (`active` / `reconnect_needed`), `created_at`, `updated_at`.

**Encryption.** AES-256-GCM via `cryptography`, which becomes a direct backend dependency.
- Each value is stored as `version(1) | key_id(1) | nonce(12) | ciphertext+tag`.
- The associated data is `notion:<owner_id>:<field>`, where field is `access`, `refresh` or `verifier`. A ciphertext copied into another learner's row, or into another column, fails to decrypt.

**Key.**
- CDK generates 32 random bytes as `<prefix>/notion/token-key` in Secrets Manager, in both modes, like `langfuse/learner-hash-key`.
- Only the API reads it: an ExternalSecret in the cloud, the root-only env file on-premise.
- Settings: `notion_token_keys` (id → key) and `notion_token_key_id` (current).
- **Rotation:** add a new key id and make it current. Rows are re-encrypted when they are next refreshed. A one-off job re-encrypts the rest, then the old key is removed.

**Never stored in plaintext.** Tokens are never in logs, API responses, traces, or the browser. The connection API returns only `status`, `workspace_name` and `lesson_parent_title`.

**Known S2 limit.** Someone with both the database and the API's environment can decrypt every token. Backups hold ciphertext only, and the key is not in a backup.

### 5.5 Refreshing (API only)

**When.** Before the API forwards an access token, if `access_expires_at - now < 5 min`:
1. Open a transaction and `SELECT … FOR UPDATE` the learner's row.
2. Check the expiry again: another process may have refreshed while this one waited.
3. Call `/token` with `grant_type=refresh_token` and `resource`, with a 5 s timeout.
4. Write the new access and refresh tokens and the new expiry, then commit.

The lock makes refresh single-writer across API replicas and processes, as Notion requires.

**Outcomes.**
- `invalid_grant`: clear both tokens and set `status = reconnect_needed`. The web shows **Reconnect Notion**.
- Network error or 5xx: answer the learner with "Notion is unavailable", keep the row, and don't retry inside the request.
- A commit fails after Notion answered: the new refresh token is lost, and only Notion's grace for the previous token can save the connection. Log it as an error. If the next refresh gets `invalid_grant`, the learner reconnects.

The agent never refreshes. A Notion 401 reaching the agent ends the step with `notion_reconnect`. The API then sets `reconnect_needed`, because the token it sent was fresh, so a 401 means the grant was revoked.

### 5.6 Disconnecting

`DELETE /api/notion/connection` deletes the row and revokes the refresh token at the advertised revocation endpoint (RFC 7009, best effort, after the commit). Disconnecting never deletes anything in Notion.

### 5.7 The fixed steps

**Handing the token to the agent.** The API sends the access token in its own header, `X-Notion-Authorization: Bearer <token>`, next to the Keycloak bearer.
- The agent reads it into `AgentContext.notion_token` (`repr=False`).
- It is never a state key, a prompt variable, a traced argument, or a `configurable` value.
- The test from ADR 0007 that checks trace payloads gets a positive control for this header too.

**Page ids.** They come only from the API's request body, and the API sets them from its own records:
- the learner's lesson parent page, or
- the page the learner picked for a conversation; how that is picked belongs to the later discussion design.

The model never sees a Notion tool, a tool description, or a page id.

| Step | Trigger | Notion tool | Arguments (built in code) | Result |
|---|---|---|---|---|
| **V** verify page | Learner sets the lesson parent, or picks a page to discuss | `notion-fetch` | `{id: <page id>}` | Title only. Proves the page is reachable. |
| **F** fetch for discussion | An ask in a conversation with a selected Notion page | `notion-fetch` | `{id: <selected page id>}` | Page text, at most 20,000 characters *(my call)*, given to the answer model as a quoted `<notion_page>` block, escaped like chunks. |
| **P** publish lesson | Learner clicks **Send to Notion** on their Lesson Note | `notion-create-pages` | `{parent: {page_id: <lesson parent>}, pages: [{properties: {title}, content: <note markdown>}]}` | URL of the new page, stored on the note as `notion_page_url`. |

**Sending again creates a new page** *(my call)*. `notion-update-page` is denied, so no existing Notion page is ever changed. The UI says so.

**Agent endpoints** (internal ClusterIP only, Keycloak bearer checked as today):
- `POST /notion/verify` and `POST /notion/publish` run steps V and P. These are small fixed graphs with no model node.
- Step F is a node in the ask graph that runs after `search` and before `answer`, only when the request carries a Notion page id.
- A failure in step F never blocks the answer. The turn goes ahead from the learner's documents, with a notice that the Notion page couldn't be read *(my call)*.

**MCP client.**
- The official `mcp` SDK `Client` over streamable HTTP, with an `httpx2` client carrying the Notion bearer (the pattern of `McpRetriever`). One session per step.
- The agent does **not** use the SDK's `OAuthClientProvider`: it never refreshes.
- After `initialize`, the step checks that `tools/list` contains the exact tool it needs. If not, it fails closed with `notion_unavailable` and an error log ("tool missing"), which guards against Notion changing its tools.
- Tool descriptions and annotations are ignored.

### 5.8 The tool policy (Cedar with `cedarpy`)

**Where it is enforced.** Every Notion call goes through one adapter method in `tutoring.adapters`:

```
NotionMcpGateway.call(tool, arguments, request_context)
```

It works in this order:
1. **Resource.** Derive the resource from the arguments it is about to send, not from what the caller says it intends:
   - `notion-fetch` → `arguments["id"]`
   - `notion-create-pages` → `arguments["parent"]["page_id"]`
2. **Shape.** Reject any argument key outside the shape that the step builds.
3. **Policy.** Call the `ToolPolicy` port, implemented by `CedarToolPolicy` with `cedarpy.is_authorized`.
4. **Send.** Only on `Allow`, call `call_tool`.

A deny raises `NotionPolicyDenied`. The step fails closed, and the deny is logged as a warning naming the action and step, never the arguments. A deny always means a bug in our code, so it is also counted.

**Files.** In `backend/src/smart_tutor/tutoring/policies/`:
- `notion.cedarschema`: entity types `Learner` and `NotionPage`; actions `notion-fetch` and `notion-create-pages`; context `{step, token_owner, selected_page, lesson_parent, learner_action}`.
- `notion.cedar`, shown here as intent:

```cedar
permit (principal is Learner, action == Action::"notion-fetch", resource is NotionPage)
  when { (context.step == "verify" || context.step == "discuss") && resource == context.selected_page };

permit (principal is Learner, action == Action::"notion-create-pages", resource is NotionPage)
  when { context.step == "publish" && resource == context.lesson_parent && context.learner_action };

forbid (principal, action, resource)
  unless { principal == context.token_owner };
// Everything else is denied by default: search, update, move, delete, comments, databases, agent sessions, …
```

**Context values.** The agent builds them from the request:
- `principal` is the Keycloak `sub` that the agent's introspection returned.
- `token_owner` is the owner id the API sends with the Notion token.
- The page ids come from the API's request body.
- `learner_action` is true only on the `/notion/publish` endpoint, which the API calls only from the learner's **Send to Notion** request.

**Startup.** The agent loads and validates the policies against the schema (`validate_policies`). It refuses to start if they are invalid, as it already does for a missing guardrail configuration.

**Packaging.**
- `cedarpy` is pinned to an exact version in the agent's dependencies.
- An import-linter contract allows `cedarpy` only in `tutoring.adapters`.

**Tests.**
- A table of allow and deny cases runs in CI. It covers every denied Notion tool, a wrong page id, a publish without `learner_action`, and a mismatched `token_owner`.
- An adapter test proves that a fake MCP server receives no call that the policy denied.

### 5.9 API surface

| Method and path | Auth | Purpose |
|---|---|---|
| `GET /notion/client-metadata.json` | none | CIMD document |
| `POST /notion/connect` | Keycloak bearer | Start the flow; returns `{authorize_url}` and sets the nonce cookie |
| `GET /notion/callback` | `state` + nonce cookie | Finish the flow; redirects to `/settings` |
| `GET /notion/connection` | Keycloak bearer | `{status, workspace_name, lesson_parent_title}` or 404 |
| `PUT /notion/connection/lesson-parent` | Keycloak bearer | Set the lesson parent from a pasted link (step V) |
| `DELETE /notion/connection` | Keycloak bearer | Disconnect and revoke |

Sending a note (`POST /notes/{id}/notion`) belongs to US-7's API. It checks that the learner can read the note, refreshes the token if needed, and calls the agent's `/notion/publish`.

Each endpoint that returns learner data gets an isolation test. Learner 2 cannot read, use, replace, or disconnect learner 1's connection, and cannot finish learner 1's OAuth attempt.

### 5.10 Failures the learner sees

| Situation | Behavior |
|---|---|
| No connection, or `reconnect_needed` | Notion actions show **Connect Notion** or **Reconnect Notion**. Ordinary questions are unaffected. |
| Notion 401 inside a step | `notion_reconnect`. The API sets `reconnect_needed`. |
| Notion 403 or 404 for a page | "This Notion page isn't shared with your connection or no longer exists." |
| Rate limited, 5xx, or timeout | `notion_unavailable` with "try again"; uses `retry_after_seconds` when present. |
| Required tool missing from `tools/list` | `notion_unavailable` and an error log for the team. |
| Policy deny | `notion_unavailable` for the learner and a warning log (a bug signal). |
| Enterprise admin blocks the client, or a guest tries to connect | The callback fails with a plain message naming the cause. |

### 5.11 Security summary

| Threat | Control |
|---|---|
| Instructions inside a Notion page (prompt injection) | Page text is quoted data, as chunks are. The model has no tools, so injected text cannot call Notion. The output guard and `can_read` are unchanged. |
| The model or an injection steers a Notion call | Fixed steps, server-set page ids, a deny-by-default Cedar check on the actual arguments, and pinned tool names. |
| Token theft | Ciphertext at rest, bound to the learner and the column. The key exists only in the API. The access token reaches the agent per request, in runtime context only. A refresh token never leaves the API. |
| Login-CSRF or code injection on connect | Single-use hashed `state`, PKCE S256, a nonce cookie, the `iss` check, and `resource` binding. |
| Cross-learner use | One row per `owner_id`, associated data bound to `owner_id`, `token_owner` checked in policy, and isolation tests. |
| Refresh replay revokes the grant | Only the API refreshes, single-writer under a row lock, with a re-check after the lock. |
| Notion changes its tools | Exact-name check against `tools/list`; deny by default for anything new. |

## 6. Changes beyond code

- **PRD.**
  - A new story for connecting Notion, sending a Lesson Note, and discussing a Notion page; the discussion part follows its own design.
  - §9.3: the Notion connection and the second token path.
  - §9.10: Notion as a third destination for learner text, only on an explicit learner action and only to the learner's own workspace.
  - §11 security row.
  - Bump the version.
- **ADR 0025:** connecting learners' Notion through Notion MCP, with CIMD, an S2 token store, fixed steps and a Cedar policy. It records the rejected options from §4.
- **Structure spec:** the module placement in §5.1, and `cedarpy` and `cryptography` in the import rules.
- **Infrastructure.**
  - CDK creates `<prefix>/notion/token-key` in both modes, and the API's ExternalSecret and the on-premise env file render it.
  - The agent's egress allows `mcp.notion.com:443`. The future NetworkPolicy (security gaps page) must include it.
- **`CONTEXT.md`:** the terms "Notion connection" and "lesson parent page".
- **Runbook:** rotating the token key, and what a change of public URL does to connections.

## 7. Delivery order

Each item is one or more tickets, made with `to-tickets` after approval.

1. **Spike.** Register with Notion (CIMD from a tunnel URL, then DCR with `http://localhost`), complete one authorization, refresh twice, and revoke. The result decides §5.2's local mode.
2. **Connection store and flow.**
   - The `notion_connections` and `notion_oauth_attempts` tables.
   - The token cipher and the CDK secret.
   - `connect`, `callback`, `GET` and `DELETE` on the connection, with refresh (§5.5).
   - The Settings card.
   - Isolation tests.
3. **Gateway and policy.**
   - `NotionMcpGateway`, the `ToolPolicy` port, and the Cedar adapter, with the policy files, schema, startup validation, and the allow/deny table.
   - The agent reading `X-Notion-Authorization` into runtime context, with the trace test and its positive control.
   - The agent's egress to `mcp.notion.com`.
4. **Lesson parent.** The agent's `/notion/verify` (step V) and `PUT /notion/connection/lesson-parent`.
5. **Publish.** The agent's `/notion/publish` (step P), tested with a fake MCP server.
6. **Send to Notion.** `POST /notes/{id}/notion`, `notion_page_url`, and the button. **Blocked by #16 (US-7).**
7. **Docs** (§6). The PRD, ADR 0025, the structure spec and `CONTEXT.md` land with item 2. The runbook lands with item 2 and is completed in item 5.

**Checking against real Notion** *(my call)*: a manual smoke script (`make notion-smoke`) runs steps V and P against a test workspace with the operator's own connection before each release. There is no CI job: refresh tokens rotate, and a reused one revokes the grant, so a token stored as a CI secret would die after its first run.

## 8. Left to the builder

- Whether the API's OAuth code uses the `mcp` SDK's discovery and PKCE helpers or plain `httpx`, as long as refresh follows §5.5 and nothing in the agent refreshes.
- Alembic migration details and index choices.
- The exact Cedar schema syntax and entity JSON for `cedarpy`, within §5.8's model.
- UI layout for the Settings card. Follow `DESIGN.md`, and ask for a design round if needed.
- How the 20,000-character cap is cut, by paragraph or by character.

## 9. Calls I made (please check)

1. Milestone M6 Launch (R2): the feature sits outside Release 1.
2. Module placement: `accounts` for the connection, `tutoring` for MCP and policy, `learning` for sending.
3. The agent is the only service that talks to Notion, also for verify and publish, so there is one egress point and one policy check.
4. Learners choose pages by pasting a link. There is no Notion search in Smart Tutor.
5. Sending again creates a new Notion page and never updates the old one.
6. Local development uses DCR, because Notion can't fetch a `localhost` metadata document.
7. Tokens are refreshed when less than 5 minutes remain.
8. A nonce cookie on the callback, on top of `state`.
9. A failed Notion fetch never blocks the answer.
10. Page text is capped at 20,000 characters.
11. Step F's ask-graph integration waits for the discussion design. This build ships connect, verify, publish and disconnect.
12. The **Send to Notion** button and endpoint are a separate ticket, blocked by US-7 (#16). Everything else proceeds now.
13. If Notion refuses localhost, local development uses a tunnel with CIMD (§5.2).
14. A manual smoke script runs against real Notion. There is no CI job.

## 10. Risks and unknowns

- Whether Notion accepts `http://localhost` redirect URIs: verify in the first ticket, before building the rest.
- Notion MCP is in beta, and its tool names and arguments may change. The exact-name check fails closed, and an eval or smoke step should run steps V and P against a test workspace.
- Notion has no MCP-specific terms of use, and Notion's general developer terms apply. **The PO confirms this use is acceptable as part of approving this design.**
- The grace period for rotated refresh tokens is unpublished. A commit lost after a refresh can force a reconnect.
- `cedarpy` is not an official AWS or Cedar binding. Pin it, test the policies in CI, and keep the `ToolPolicy` port, so an OPA sidecar or AgentCore Policy can replace it without touching the steps.
- The S2 key sits in the API's process memory (§5.4).

## Sources

- Notion: [build an MCP client](https://developers.notion.com/guides/mcp/build-mcp-client), [get started with MCP](https://developers.notion.com/guides/mcp/get-started-with-mcp.md), [MCP tools](https://developers.notion.com/guides/mcp/tools-faqs), [MCP security best practices](https://developers.notion.com/guides/mcp/mcp-security-best-practices.md), [rate limits](https://developers.notion.com/guides/mcp/rate-limits.md)
- MCP spec: [client registration (2026-07-28)](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization/client-registration.md), [tools (annotations are untrusted)](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)
- Policy engines: [cedarpy](https://pypi.org/project/cedarpy/), [Policy in AgentCore](https://aws.amazon.com/about-aws/whats-new/2026/03/policy-amazon-bedrock-agentcore-generally-available), [regorus](https://docs.rs/crate/regorus/0.9.1/source/README.md), [regopy](https://pypi.org/project/regopy/)
- MCP Python SDK: [OAuth client](https://github.com/modelcontextprotocol/python-sdk/blob/main/src/mcp/client/auth/oauth2.py)
