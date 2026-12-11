# Debug the app services locally

Start `api`, `agent`, `mcp`, `worker` and `web` yourself, with the debugger already listening. Attach and set breakpoints later, whenever you need to. A service runs as usual until it hits a breakpoint. The evaluation commands work differently: see [Debug the evaluation commands](#debug-the-evaluation-commands).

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

## Debug the evaluation commands

The evaluation code lives in `backend/evals/` (see its [README](../../backend/evals/README.md)). Its commands differ from the services: each one **runs once and exits**. So either let VS Code start it (F5), or start it with `--wait-for-client`, and nothing happens until you attach.

### How evaluation works

Datasets, review queues and experiment results live in Langfuse, in the `smart-tutor-evals` project.

```mermaid
flowchart LR
    H["Hand-written examples<br/>evals/datasets/*.yaml"] --> P
    G["1. Generate candidates<br/>evals.generate"] --> Q["2. Review queue<br/>in Langfuse"]
    Q --> P["3. Publish<br/>evals.publish"]
    P --> V["Dataset versions<br/>smoke-vN, full-vN"]
    L["4. Load eval learners<br/>evals.learners"] --> R
    V --> R["5. Run a split<br/>evals.run"]
    T["evals/thresholds.yaml"] --> R
    R --> X["Gate: pass, fail, not run"]
    Q --> M["Train the topic check<br/>evals.topic_check.train"]
```

#### 1. Generate candidates

```mermaid
sequenceDiagram
    actor Dev
    participant Gen as evals.generate
    participant PDF as Seed PDFs
    participant Judge as Judge model (Bedrock)
    participant LF as Langfuse
    Dev->>Gen: ask, injection or topic_check
    opt ask only
        Gen->>PDF: download and cut into chunks
    end
    Gen->>Judge: write drafts
    Judge-->>Gen: questions or messages
    Gen->>LF: create one trace per candidate
    Gen->>LF: add the traces to the review queue
```

#### 2 and 3. Review and publish

```mermaid
sequenceDiagram
    actor Dev
    participant LF as Langfuse
    participant Pub as evals.publish
    Dev->>LF: set accepted to True or False, complete the item
    Dev->>Pub: publish
    Pub->>LF: read accepted candidates and the newest full version
    Pub->>Pub: add the hand-written examples
    opt topic_check
        Pub->>Pub: keep only the eval share (30%)
    end
    loop smoke and full
        alt examples changed
            Pub->>LF: create the next dataset version
        else nothing changed
            Pub-->>Dev: unchanged
        end
    end
```

#### 4. Load the eval learners

Needed once, before the first run, and again when the seed corpus changes.

```mermaid
sequenceDiagram
    actor Dev
    participant L as evals.learners
    participant KC as Keycloak
    participant API
    participant S3 as LocalStack S3 and SQS
    participant W as Worker
    Dev->>L: load libraries
    L->>KC: sign in as each eval learner
    loop each seed document
        L->>API: duplicate check by SHA-256
        L->>API: start an upload (new documents only)
        L->>S3: send the PDF to the presigned URL
    end
    S3->>W: upload event
    W->>W: describe, chunk and embed (Bedrock)
    loop until every document is ready
        L->>API: poll the document, choose its subjects
    end
```

#### 5. Run a split and gate it

```mermaid
sequenceDiagram
    actor Dev
    participant Run as evals.run
    participant Graph as Ask graph (inside evals.run)
    participant API
    participant MCP as MCP server
    participant BR as Bedrock
    participant LF as Langfuse
    Dev->>Run: --split smoke or full
    Run->>Run: load thresholds.yaml, find the suites in evaluators/
    loop each dataset
        Run->>LF: newest or pinned version of the split
        opt datasets that ask as a learner
            Run->>API: sign in the eval learners, check their documents
        end
        loop each example, 4 at a time
            alt ask and injection datasets
                Run->>Graph: run the graph in this process
                Graph->>MCP: search with the learner's token
                MCP-->>Graph: chunks
                Graph->>BR: answer
                Graph-->>Run: answer, citations, decline
            else injection_descriptions dataset
                Run->>API: read the stored description
            else question_screen dataset
                Run->>BR: screen the question
            else topic_check dataset
                Run->>Run: local classifier (skipped without a model)
            end
            Run->>BR: judge evaluators, for the metrics that need one
            Run->>LF: trace and scores
        end
    end
    Run->>Run: compare the scores with the thresholds
    Run-->>Dev: gate table and exit code
```

#### Train the topic check

```mermaid
sequenceDiagram
    actor Dev
    participant Tr as evals.topic_check.train
    participant LF as Langfuse
    Dev->>Tr: train
    Tr->>LF: read accepted messages
    Tr->>Tr: split by hash, add hand-written examples to the eval share
    alt --dry-run
        Tr-->>Dev: counts only
    else training
        Tr->>Tr: train SetFit, pick the threshold, export to ONNX
        alt targets met
            Tr-->>Dev: model written to backend/models/topic_check
        else targets missed
            Tr-->>Dev: exit 1, nothing written
        end
    end
```

### Before you run one

- Set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL` in `.env` to your keys for `smart-tutor-evals`. The Langfuse host must be on (see [Langfuse host](langfuse-host.md)).
- Have valid AWS credentials for Bedrock. Generating, loading learners and running a split cost money.
- Do the one-time setup under [Before you start](#before-you-start).

### Debug configs

`.vscode/launch.json` has two configs for each command. Use one or the other:

| Command | Press F5 (VS Code starts it) | Run it yourself, then attach | Port |
|---|---|---|---|
| Generate | **Evals: generate** (asks for the dataset and count) | **Attach: Evals generate** | 10465 |
| Publish | **Evals: publish (dry run)** | **Attach: Evals publish** | 10464 |
| Load learners | **Evals: load learners** | **Attach: Evals learners** | 10467 |
| Run a split | **Evals: run split** (asks for the split) | **Attach: Evals run** | 10466 |
| Train the topic check | **Evals: train topic check (dry run)** | **Attach: Evals train** | 10468 |

The **Evals: …** configs use `backend/.venv`, which needs the `eval` extra. Install it once, and again after `make sync`, which removes it:

```powershell
cd backend; uv sync --extra ingest --extra guard --extra topic --extra eval
```

A real publish or training run is left to the terminal.

### Attach from a terminal

Set your breakpoints, run the command from the repository root, then pick its attach config and press F5.

**Generate** (no app service needed). It adds real items to your review queue, so keep `--per-type` small. Replace `ask` with `injection` or `topic_check`.

```powershell
cd backend; uv run --env-file ../.env --extra eval --extra ingest --extra guard --extra topic python -m debugpy --listen 127.0.0.1:10465 --wait-for-client -m evals.generate ask --per-type 1
```

**Publish** (no app service needed). Keep `--dry-run` while debugging: a real publish creates dataset versions that Langfuse can't delete through its API.

```powershell
cd backend; uv run --env-file ../.env --extra eval python -m debugpy --listen 127.0.0.1:10464 --wait-for-client -m evals.publish --dry-run
```

**Load the eval learners** (needs the API and the worker). `--timeout` is how long to wait for each learner's documents. Raise it if you will pause in the worker.

```powershell
cd backend; uv run --env-file ../.env --extra eval --extra ingest python -m debugpy --listen 127.0.0.1:10467 --wait-for-client -m evals.learners --timeout 3600
```

**Run a split** (needs the API, the MCP server and loaded eval learners, but not the agent service, the worker or the web app).

```powershell
cd backend; uv run --env-file ../.env --extra eval --extra guard --extra topic python -m debugpy --listen 127.0.0.1:10466 --wait-for-client -m evals.run --split smoke
```

**Train the topic check** (no app service needed). Without `--dry-run` it trains, so use `--extra eval --extra train`.

```powershell
cd backend; uv run --env-file ../.env --extra eval python -m debugpy --listen 127.0.0.1:10468 --wait-for-client -m evals.topic_check.train --dry-run
```

### Where to put breakpoints

Paths are relative to `backend/`.

| Command | File and function |
|---|---|
| Generate | `evals/generate.py` → `main`; `evals/generators/` → the dataset's generator's `generate` (`AskGenerator` in `ask.py`, `InjectionGenerator` in `injection.py`, `TopicCheckGenerator` in `topic_check.py`), then its `write_candidates`; `evals/review.py` → `submit` |
| Publish | `evals/publish.py` → `main`, `split_examples`; `evals/dataset.py` → `publish_split` |
| Load learners | `evals/learners.py` → `load_library`, `upload`, `_advance` |
| Run: one example | `evals/targets.py` → `AskTarget.__call__`; the nodes in `src/smart_tutor/apps/agent/nodes/` |
| Run: scoring and gate | the files in `evals/evaluators/`; `evals/gate.py` → `check` |
| Train | `evals/topic_check/train.py` → `main` |

**Agent breakpoints during a run** hit in the `evals.run` debug session, because the graph runs inside that process. Only retrieval leaves it: to follow `search_tool`, also attach to the MCP server.

**One example only:** `evals.run` has no option to run a single dataset or example, and it works on 4 examples at once. Right-click a breakpoint, choose **Edit Breakpoint**, and add a condition such as `inputs["question"] == "…"` in `AskTarget.__call__`, or `state["question"] == "…"` in a node.

### Pausing during a run

| Where you pause | What happens |
|---|---|
| API | The eval process waits 60 s for the API, then the call fails. |
| MCP server | The graph waits 5 minutes for a search result. |
| For longer than 15 minutes | The learner's token expires. The ask target signs in again and replays the example once. |
| Topic check or question screen | They time out and let the question through (see [Timeouts](#timeouts-while-youre-paused)). |

An example that fails because you paused is scored as a failure, and the scores are still sent to Langfuse. **Never gate a release on a run you debugged.**

## Troubleshooting

| Problem | Check |
|---|---|
| A port is already in use | Docker app containers (step 3), or an earlier run: `Get-NetTCPConnection -LocalPort 10450 -State Listen` shows the owning process id. |
| Attach fails to connect | The service's terminal is still running, and you picked the config for that service. |
| A breakpoint never hits | You're attached to the service that runs that code, and VS Code has the same checkout open. |
| Startup stops with `AWS_ENDPOINT_URL_... is not set`, or `.env` seems ignored | A variable set in your shell wins over `.env`. See the notes under "Run the app" in the [README](../../README.md#run-the-app). |
| Chat or upload processing fails with an AWS error | Your AWS credentials for the profile in `.env` are missing or expired. |
