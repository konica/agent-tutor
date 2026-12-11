# Debug the app services locally

Start `api`, `agent`, `mcp`, `worker` and `web` yourself, with the debugger already listening. Attach and set breakpoints later, whenever you need to. A service runs as usual until it hits a breakpoint.

## Ports

| Service | App port | Debugger port | VS Code config to attach |
|---|---|---|---|
| API | 10450 | 10460 | **Attach: API** |
| Agent | 10451 | 10461 | **Attach: Agent** |
| RAG MCP server | 10452 | 10462 | **Attach: MCP server** |
| Ingestion worker | none | 10463 | **Attach: Worker** |
| Web (Vite) | 10453 | none (browser debugger) | see [Web](#web) |

## Before you start

You need VS Code with the Python Debugger extension, `uv`, Node.js, Docker, and an AWS profile that can call Bedrock in us-east-1 (the agent, MCP server and worker use it).

1. Copy `.env.example` to `.env` in the repository root, if you haven't.
2. Start the dependency services (Postgres, Keycloak, LocalStack, Mailpit):

   ```powershell
   docker compose up -d
   ```

3. If the app services are running in Docker, stop them, because they hold ports 10450–10453:

   ```powershell
   docker compose --profile app stop api agent mcp worker web
   ```

4. Install dependencies and apply the database schema:

   ```powershell
   cd backend; uv sync --extra ingest --extra guard --extra topic; uv run --env-file ../.env python -m smart_tutor.apps.jobs.migrate; cd ..
   cd web; npm ci; cd ..
   ```

## Start the services

Start all five with one command, or open one terminal per service. Run either from **the repository root**.

### All five with one command

In Git Bash:

```bash
make -j5 api-debug agent-debug mcp-debug worker-debug web
```

`-j5` runs the five services side by side in one terminal, with their logs mixed together. Then [attach](#attach-and-set-breakpoints) to whichever you need. Ctrl+C stops them all, so to restart one service on its own, use separate terminals instead.

The commands below start one service each. Start only the ones you need (see [Where to put the first breakpoint](#where-to-put-the-first-breakpoint)).

### PowerShell

API:

```powershell
cd backend; uv run --env-file ../.env python -m debugpy --listen 127.0.0.1:10460 -m uvicorn smart_tutor.apps.api.main:app --port 10450
```

Agent:

```powershell
cd backend; uv run --env-file ../.env --extra guard --extra topic python -m debugpy --listen 127.0.0.1:10461 -m uvicorn smart_tutor.apps.agent.server:app --port 10451
```

RAG MCP server. It signs in to Keycloak as its own client, so it needs three variables that override `.env`. Use a terminal for this service only, because they stay set in it:

```powershell
cd backend; $env:SMART_TUTOR_KEYCLOAK_CLIENT_ID="rag-mcp"; $env:SMART_TUTOR_KEYCLOAK_CLIENT_SECRET="local-mcp-secret"; $env:SMART_TUTOR_KEYCLOAK_AUDIENCE="rag-mcp"; uv run --env-file ../.env python -m debugpy --listen 127.0.0.1:10462 -m smart_tutor.apps.mcp_server.server
```

Worker:

```powershell
cd backend; uv run --env-file ../.env --extra ingest python -m debugpy --listen 127.0.0.1:10463 -m smart_tutor.apps.worker.main
```

Web:

```powershell
cd web; npm run dev
```

Keep `--env-file ../.env`. Without it, boto3 skips LocalStack and calls real AWS.

### Git Bash, with `make`

```bash
make api-debug
make agent-debug
make mcp-debug
make worker-debug
make web
```

These run the same commands, including the MCP server's three variables.

## Attach and set breakpoints

1. Open the repository root folder in VS Code. Open the same checkout you started the services from, or breakpoints won't bind.
2. Click in the margin next to a line to set a breakpoint.
3. Open **Run and Debug** (Ctrl+Shift+D), pick **Attach: …** for the service, and press F5. Repeat for other services: VS Code debugs several at once.
4. Trigger the code (see the next section). Use F10 to step over, F11 to step into, F5 to continue.

Disconnecting the debugger leaves the service running, so you can attach again later.

**Code that runs at startup** (settings, app factory, model loading) has already run by the time you attach. Add `--wait-for-client` after the `--listen` address, and the service waits for you:

```powershell
cd backend; uv run --env-file ../.env python -m debugpy --listen 127.0.0.1:10460 --wait-for-client -m uvicorn smart_tutor.apps.api.main:app --port 10450
```

**Library code** (LangGraph, LangChain, FastAPI) is skipped by default. To step into it, add `"justMyCode": false` to the attach config in `.vscode/launch.json`.

**Without terminals:** the **API**, **Agent**, **MCP server** and **Worker** configs (and **API + Worker**) start the service under the debugger when you press F5. For one service, use either its launch config or its terminal command, not both, because they take the same port.

## Where to put the first breakpoint

Paths are relative to `backend/src/smart_tutor/`.

| To follow | Run | File and function | Trigger it by |
|---|---|---|---|
| A question reaching the API | API, web | `apps/api/routes/threads.py` → `ask_in_new_thread`, `ask_in_thread` | asking a question in Chat |
| The agent's steps | API, agent, MCP, web | `apps/agent/server.py` → `ask`; `apps/agent/nodes/` → `topic_check`, `screen`, `search`, `answer` | asking a question in Chat |
| Retrieval | API, agent, MCP, web | `apps/mcp_server/server.py` → `search_tool` | asking a question in Chat |
| An upload being processed | API, worker, web | `apps/worker/main.py` → `run_once`, on the line inside `for message in messages`; `knowledge/application/ingestion_service.py` → `ingest_upload` | uploading a PDF you haven't uploaded before |

Sign in at <http://localhost:10453> as `learner@example.com` / `learner`.

## Web

Vite serves source maps, so you can set breakpoints in the original TypeScript.

- **In the browser:** press F12, open **Sources**, and find the file under `src/`. Good starting points are `src/api/chat.ts` and `src/api/sse.ts`.
- **In VS Code:** add this to `configurations` in `.vscode/launch.json`, start `npm run dev`, then run **Web (Chrome)**. It opens a separate Chrome window, so sign in again there.

  ```json
  {
    "name": "Web (Chrome)",
    "type": "chrome",
    "request": "launch",
    "url": "http://localhost:10453",
    "webRoot": "${workspaceFolder}/web"
  }
  ```

Vite reloads the page when you edit code. Keep it on port 10453: Keycloak and the S3 bucket allow only that origin.

## Timeouts while you're paused

The other services keep running while one is paused, so their timeouts still apply.

| Where you pause | What happens | To get more time |
|---|---|---|
| Agent or MCP server, before the answer starts | After 120 s without an event from the agent, the API gives up and the chat shows an error. | Resume sooner, then ask again. |
| Any service in a chat request, for a long time | The access token lasts 15 minutes. Once it expires, the next service rejects it. | Reload the web app and ask again. |
| Inside the topic check | It has 250 ms. It then lets the question through. | `SMART_TUTOR_TOPIC_CHECK__TIMEOUT_MS` |
| Inside the question screen | It has 1 s. It then lets the question through, unscreened. | `SMART_TUTOR_QUESTION_GUARD_TIMEOUT_SECONDS` |
| Worker, on a message | After 30 s the queue makes the message visible again. A second worker, if one is running, processes the same upload. | Run only one worker. |
| Inside the PDF parser | It runs in a child process that is killed after 300 s. | `SMART_TUTOR_EXTRACTION_TIMEOUT_SECONDS` |

Set a variable in the terminal before the start command, for example `$env:SMART_TUTOR_QUESTION_GUARD_TIMEOUT_SECONDS="600"`.

**The PDF parser** (`knowledge/adapters/pypdf_extractor.py`) runs in a separate process. A breakpoint there binds only if the debugger follows child processes, which is debugpy's default. If it never hits, debug the parser through `backend/tests/unit/knowledge/test_pypdf_extractor.py` instead.

**Re-running a message:** if you stop the worker in the middle of a message and start it again, it receives the same message after about 30 s. After 5 receives the message moves to the dead-letter queue; upload the file again.

## After you edit code

Backend debug runs don't reload. Press Ctrl+C in the service's terminal, run the command again, and attach again.

## Troubleshooting

| Problem | Check |
|---|---|
| A port is already in use | Docker app containers (step 3), or an earlier run: `Get-NetTCPConnection -LocalPort 10450 -State Listen` shows the owning process id. |
| Attach fails to connect | The service's terminal is still running, and you picked the config for that service. |
| A breakpoint never hits | You're attached to the service that runs that code, and VS Code has the same checkout open. |
| Startup stops with `AWS_ENDPOINT_URL_... is not set`, or `.env` seems ignored | A variable set in your shell wins over `.env`. See the notes under "Run the app" in the [README](../../README.md#run-the-app). |
| Chat or upload processing fails with an AWS error | Your AWS credentials for the profile in `.env` are missing or expired. |
