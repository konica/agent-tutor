# Agent tool policy as code: how should Smart Tutor decide what a tool call may do?

- Date: 2026-12-18
- Status: research note (no decision recorded yet)
- Related: #372 (tool policy file, the draft design), #373 (this research), ADR 0015 (no checkpointer), ADR 0018 (guard layering), ADR 0019 (question screen fails open), ADR 0014 (worker egress proxy)

## Question

Release 2 gives the agent model-chosen tools, starting with web search, and some of them need the learner's approval. How should Smart Tutor enforce a **tool policy as code** for its LangGraph agent? It must work on-premise (Compose on one VM) and on EKS with no cloud policy service, fail closed, keep tokens and user ids out of prompts, state and traces, and build on LangChain/LangGraph primitives.

## Answer

**Keep the draft in #372: a YAML file plus a small Python `ToolPolicy`, enforced by LangChain middleware. Change how it plugs in.** None of Cedar, OPA, or Cerbos buys anything for two or three tools with per-tool rules and one author team. Each would add a second language, and OPA and Cerbos also add a container.

How it plugs in:
1. **The answer step becomes a `create_agent` graph added as a node** of our `StateGraph`. Middleware only exists inside `create_agent`. Search stays a fixed step before it.
2. **Our own `ToolPolicyMiddleware` goes first.** Its `wrap_tool_call` denies by default and never calls the tool on deny or on error. It also takes denied tools off the list the model sees.
3. **`HumanInTheLoopMiddleware(interrupt_mode="per_call")` comes next**, configured from the policy's `ask` tools. Reviewers may approve or reject only.
4. **`ToolCallLimitMiddleware` comes last**, with `thread_limit` and one LangGraph thread per answer, for the per-answer cap.
5. **The parent graph compiles with `AsyncPostgresSaver`.** Run it with `durability="exit"` and `thread_id = run_id`, and delete the thread when the answer ends.

The HITL middleware **cannot** be the deny mechanism. Its defaults fail open in two ways:
- A tool missing from `interrupt_on` is auto-approved.
- A `when` predicate that returns `False`, including on resume, runs the tool even if the reviewer rejected it.

**What #372 should change:**
- `when` already exists in our locked `langchain` 1.4.3. Only per-call mode needs 1.4.6 or later.
- A v1 policy with per-tool decisions needs no `when` predicate at all.
- The policy version must be pinned in the paused state, so a policy changed by a deploy cannot flip a rejected call to "run".
- `search: allow` should leave the YAML for as long as search stays a fixed graph step.

**Move to an engine later, when needed.** Cedar, through the community `cedarpy` bindings, is the first candidate. The triggers are rules that depend on who the principal is and how they relate to the resource (Release 4 sharing and groups), many tools with argument-level rules, or policy authors who are not developers.

## Constraints

- **Agent today:** `backend/src/smart_tutor/apps/agent/graph.py:38-49` builds a hand-written `StateGraph`: `topic_check → screen → search → answer`, compiled without a checkpointer (ADR 0015). The model chooses no tools. PRD §5 lists web search as a non-goal (`sdd/prd.md:164`), and §9.2 says "retrieval is never a model decision" (`sdd/prd.md:399`).
- **Product owner decision (2026-10-14):** web search and other approval tools come in Release 2. A paused answer uses LangChain HITL middleware and a Postgres checkpointer, for paused answers only, keyed by run id.
- **Fail closed:** the opposite of the question screen, which fails open (ADR 0019).
- **Deployment:** on-premise by default (ADR 0012), with native-cloud EKS as an opt-in. No cloud policy service. Worker egress already goes through a Squid allowlist with a deploy-time check (ADR 0014, `deploy/on-premise/check-egress.py`).
- **Privacy:** the learner's token is `AgentContext.access_token`, runtime context with `repr=False` (`backend/src/smart_tutor/apps/agent/state.py:19-20`). It never goes into prompts, state, logs, or traces. The only user id traces carry is the learner hash (ADR 0023). Checkpoints hold graph state, including chunk text, which PRD §9.2 says must not be kept (ADR 0015).
- **Team rule:** build on `create_agent`, middleware, and `ToolNode`. Subclass or configure only to fill a gap.
- **Scale:** a pilot of 50 learners or fewer and a small developer team.

## 1. LangChain and LangGraph mechanics

### Versions (checked on PyPI and GitHub releases, 2026-12-18)

| Package | Locked (`backend/uv.lock`) | Newest | Relevant change |
|---|---|---|---|
| `langchain` | 1.4.3 (2026-09-28) | 1.7.0 (2026-12-15) | `when` predicate since 1.3.3 (2026-06-02, PR #37579). `interrupt_mode="per_call"` since 1.4.6 (2026-10-14, PR #41062). HITL "approval gates silently failing open" fix (#39247) and `ToolErrorMiddleware` (#38781) in 1.4.0. Synthetic reject messages tagged with metadata since 1.5.2. |
| `langgraph` | 1.2.12 | 1.3.4 (2026-12-16) | `langchain` 1.7.0 requires `langgraph>=1.3.2,<1.4` (PyPI metadata). |
| `langgraph-prebuilt` | 1.1.0 | 1.1.3 (2026-11-19) | 1.1.1 (2026-10-15): `ToolNode` re-raises interrupts raised in a `wrap_tool_call` wrapper instead of handling them as tool errors (#9232). `langgraph` 1.3.4 requires `>=1.1.3`. |
| `mcp` | 2.2.0 | 2.3.0 (2026-10-02) | Spec 2026-07-28 types. |

PR #37579 is titled "add `interrupt_mode` and `when`", but its body and the 1.4.3 source add only `when`. `interrupt_mode` first appears in 1.4.6.

### What each primitive does

- **`HumanInTheLoopMiddleware`, batched mode (1.4.3)**
  - `after_model` collects the gated calls of one model turn into one `interrupt()` and expects an ordered list of decisions back (`langchain/agents/middleware/human_in_the_loop.py:427-525`, the `interrupt` at :481).
  - `when` receives a `ToolCallRequest` built with `tool=None` (:209-231). A missing `when` means "interrupt" (:403).
  - **"If a tool doesn't have an entry, it's auto-approved by default"** (:257).
- **Per-call mode (1.7.0 source)**
  - `wrap_tool_call` raises one `interrupt(value, response_schema=...)` per gated call, as the call starts (`human_in_the_loop.py@langchain==1.7.0:730-760`, :982-1011).
  - The predicate receives the real request, with the tool set (:375-376).
  - Docs: "Use per-call mode for new agents. LangChain plans to make it the default in the next major release" (docs, human-in-the-loop, "Set the interrupt mode").
- **The determinism rule**
  - "The predicate runs again when the agent resumes, so it must return the same result for the same call. If it returns `False` on resume, the tool runs and the reviewer's answer is ignored, even a `reject`" (docs, "Conditional interrupts"; source :378-380).
  - The per-call ordering warning: middleware listed before HITL "runs again up to the pause, so it must not have side effects before calling `handler`" (source :557-567).
- **`AgentMiddleware.wrap_tool_call`** (`langchain/agents/middleware/types.py:674`)
  - It wraps each tool call. Returning a `ToolMessage` without calling `handler` means the tool never runs.
  - `create_agent` composes every middleware's wrapper into the `ToolNode` it builds (`langchain/agents/factory.py:1141-1145`).
- **`ToolCallLimitMiddleware`**
  - It counts in `after_model` and supports `thread_limit`, `run_limit`, and `exit_behavior` of `continue`, `error`, or `end` (`tool_call_limit.py:23`, :141-208, :325-470).
  - The run counter is an `UntrackedValue` (:50), which is "never checkpointed" (`langgraph/channels/untracked_value.py:16`). By that source, a run count does not survive a pause and resume (inferred, not tested). A thread count does.
  - The source default for `exit_behavior` is `"continue"` (1.4.3 and 1.7.0, :208), but the built-in middleware docs say `end`. Always set it explicitly.
- **`ToolNode` errors**
  - An unknown tool name returns an error `ToolMessage` and never runs anything (`langgraph/prebuilt/tool_node.py:1268-1280`).
  - The default `handle_tool_errors` turns only `ToolInvocationError` into a message and re-raises everything else (:383-392).
  - In prebuilt 1.1.0, any exception from a `wrap_tool_call` wrapper is caught by `except Exception` (:1054-1061). With `handle_tool_errors=True`, an approval interrupt would become an error message and the pause would be lost. Prebuilt 1.1.1 adds `except GraphBubbleUp: raise` (GitHub `prebuilt==1.1.1`, `tool_node.py:1072-1075`).
- **`interrupt()`** (`langgraph/types.py:887-906`): "The graph resumes from the start of the node, **re-executing** all logic", and resume values are matched "based on their order in the node". It needs a checkpointer and a `thread_id`.
- **Durability** (`langgraph/types.py:98-104`): `"exit"` persists "only when graph execution exits — successfully, with an error, or due to a human-in-the-loop interrupt" (docs, checkpointers, "Durability modes"). `delete_thread` removes all checkpoints of a thread (same page).
- **Runtime context** is "Static … Single run … `context` argument to `invoke`/`stream`" (docs, concepts/context, lines 25-31). A resume therefore passes a fresh `AgentContext` with the token. That the context is never written to a checkpoint is inferred from this; a test must confirm it.

### Fail-open traps the policy must close

| Trap | Source | Our guard |
|---|---|---|
| Tool not in `interrupt_on` → auto-approved | `human_in_the_loop.py:257` | `ToolPolicyMiddleware` denies anything not `allow`/`ask` before HITL sees it |
| `when` returns `False` on resume → tool runs despite `reject` | docs; 1.7.0 :378-380 | v1 uses no `when`; policy version pinned in state; version mismatch on resume → deny |
| Reviewer `edit` changes args after policy decided | HITL `_apply_edit` runs inside the policy wrapper in per-call order | Learner gets `approve`/`reject` only |
| Interrupt swallowed as tool error | `tool_node.py:1054-1061` (prebuilt 1.1.0) | Upgrade to prebuilt ≥1.1.1; keep HITL before `ToolErrorMiddleware`/`ToolRetryMiddleware` |
| Run counter lost across pause | `tool_call_limit.py:50`, `untracked_value.py:16` | Use `thread_limit` with thread = one answer |
| Empty `allowed_decisions` silently disabled a gate | fixed in 1.4.0 (#39247): now `ValueError` (`human_in_the_loop.py:280-304`) | Policy loader builds configs; unit test |

### Fitting middleware into our hand-built `StateGraph`

| Option | How | For | Against |
|---|---|---|---|
| **1. `create_agent` as the answer node** (recommended) | `answer = create_agent(model, tools, middleware=[...], state_schema=...)` and `.add_node("answer", answer)`. Compiled with no checkpointer of its own, it inherits the parent's (docs, use-subgraphs, "per-invocation" mode, lines 313-343). | Uses HITL, limit, and error middleware as shipped. Interrupts propagate to the parent. Subgraph state can be inspected when added as a node. | The answer node changes shape: today it streams one model call with the guard. Streaming tokens from a subgraph needs `subgraphs=True` (docs, streaming:623). |
| 2. `ToolNode(wrap_tool_call=...)` in our graph | Add `model → tools → model` edges ourselves and pass a policy wrapper. | No `create_agent`. | No `AgentMiddleware`. We rebuild the HITL decision handling, the per-call schema, and the limit counting: the custom wrappers the team rule forbids. |
| 3. Call `interrupt()` in a node | Our own approval node between model and tools. | Smallest code. | Same as 2, plus we own resume ordering, and the batched-mode pitfalls come back. |

**Resume needs:**
- the same `thread_id` (= run id)
- a checkpointer on the parent
- `Command(resume={interrupt_id: decision})` in per-call mode
- a fresh `context=AgentContext(...)`
- a policy and middleware that give the same answer for the same call

The `ToolPolicy` is a pure function of (policy version, tool name, args, calls so far in state), so it repeats on resume by construction. Record its trace event after the HITL answer, or tag it with `resumed=true`, because the wrapper runs again on resume (source :557-567).

## 2. Policy engines usable in-process or as a sidecar

| Engine | Form from Python | License | Maintenance (2026-12-18) | Testing and proof | Latency | Compose / EKS |
|---|---|---|---|---|---|---|
| **Python `ToolPolicy` + YAML** | In-process; Pydantic model of the file | ours | ours | pytest table of cases; startup validation | a dict lookup (not measured; negligible) | nothing new |
| **Cedar via `cedarpy`** | In-process Rust extension: `is_authorized`, `is_authorized_batch`, `is_authorized_partial`, `validate_policies`, `format`, reusable `PolicySet` | Apache-2.0 | 4.12.2 (2026-10-14) tracks engine 4.12. The engine is at v4.16.0 (2026-12-16). 71 stars. "_not_ officially supported by AWS or the Cedar Policy team" (README). Wheels for Linux x86_64/aarch64 and Python 3.10–3.14 | Schema validator. Lean formalization and differential testing (`cedar-spec`). SymCC proves never-errors, always-allows/denies, equivalence, and subsumption with counterexamples, but it is a Rust crate that `cedarpy` doesn't expose | README benchmark: parsing a ~60-rule policy costs ~1.4 ms per call, removed by `PolicySet.from_str` reuse. Our case is unmeasured | nothing new; a wheel in the agent image |
| Cedar via `cedar-python` (sondera-ai) | Same idea | Apache-2.0 | 0.1.4 (2026-01-20), 7 stars | — | — | — |
| **OPA** | Sidecar REST on localhost. Wasm needs a community Python SDK. The Go SDK is Go only (docs, integration) | Apache-2.0 | v1.23.3 (2026-12-16); CNCF graduated. Core maintainers joined Apple in Aug 2025; governance and license unchanged (OPA blog, 2025-08-20) | `opa test` with `test_` rules, `with` mocks, `--coverage` (docs, policy-testing). Decision logs with `decision_id`, input, result, bundle `revision`, masking via `data.system.log.mask`, console output with no remote server (docs, decision logs) | Typical budget "in the order of 1 millisecond" (docs, policy-performance). Localhost HTTP is unmeasured | One more container on the t3.large; an EKS sidecar. If it's down, fail closed means no tool calls |
| **Cerbos PDP** | Sidecar or service (gRPC/HTTP), Python SDK | Apache-2.0 | v0.58.0 (2026-11-23) | Built-in policy tests (unverified detail) | unmeasured | Same as OPA |
| OpenFGA | Service (ReBAC, Zanzibar) | Apache-2.0 | active | model tests | — | A relationship store, not a tool policy. Belongs to Release 4 `can_read`, if anywhere |

**Notes:**
- **Cedar semantics fit "default deny".**
  - "By default, the decision is `Deny`", and a satisfied `forbid` overrides any `permit` (docs, authorization).
  - The trap: "if a policy's evaluation returns `error` … it is skipped". An erroring `forbid` therefore does not deny. A Cedar adapter must deny when the response has any diagnostics error.
  - Cedar answers only allow or deny. Expressing `ask` needs a second action (for example `call_without_approval`) or policy annotations. This is design work; I found no Cedar convention for it.
- **OPA returns any JSON**, so `{"decision": "ask", "max_calls": 3}` is natural. The cost is Rego, a sidecar, and an HTTP hop on every call. No Python SDK is listed on the integration page.
- **Cloud-hosted references, not options:**
  - **Policy in Amazon Bedrock AgentCore**
    - It "intercepts all agent traffic through Amazon Bedrock AgentCore Gateways and evaluates each request against defined policies".
    - Policies are written in Cedar, or in natural language that is turned into Cedar and checked with automated reasoning. Temporal (session) rules are written in "Dogwood".
    - Decisions are logged to CloudWatch (AWS devguide, policy).
    - It requires routing every tool through the AgentCore Gateway, an AWS service.
  - **Amazon Verified Permissions** is "a scalable, fine-grained permissions management and authorization service". The client "calls authorization APIs to evaluate the Cedar policies stored with the service", on Cedar 4.12 (AWS user guide).
  - Both put a cloud API call on every decision, which breaks "no cloud policy service" on-premise. They are useful as a design reference: AgentCore validates against a tool schema, has a `LOG_ONLY` vs `ENFORCE` mode (AWS Builder Center post, secondary), and has temporal rules. Because both use Cedar, choosing Cedar later keeps a migration path open.

## 3. Enforcement points

| Point | Enforces | Stops | Does not stop |
|---|---|---|---|
| **(a) Agent, before each tool call** (`ToolPolicyMiddleware` → HITL → limit) | which tools exist for the model; allow/ask/deny; per-answer caps; argument checks (for example URL scheme, query length) | a prompt-injected model calling a denied tool or looping | a compromised agent process, which can skip its own middleware |
| **(b) MCP server** | identity and data access: the token's audience (`aud=rag-mcp`, `apps/mcp_server/server.py:70`), `can_read` in SQL, input validation, rate limits | a compromised or confused agent reading another learner's data | calls to tools outside our MCP server (web search) |
| **(c) Network egress** (Squid allowlist like ADR 0014, #371) | which hosts the agent process can reach at all | a compromised agent sending data to arbitrary hosts; a policy bug that allows a new tool | exfiltration through an allowed host (for example inside a web-search query) |

**MCP tool annotations are hints, not policy.**
- The installed type says: "all properties in ToolAnnotations are **hints** … Clients should never make tool use decisions based on ToolAnnotations received from untrusted servers" (`mcp_types/_types.py:1365-1371`).
- The defaults are pessimistic: `readOnlyHint` false, `destructiveHint` true, `idempotentHint` false, `openWorldHint` true (:1377-1408).
- Spec 2026-07-28: "clients **MUST** consider tool annotations to be untrusted unless they come from trusted servers". There "**SHOULD** always be a human in the loop with the ability to deny tool invocations". Clients **SHOULD** "Prompt for user confirmation on sensitive operations", "Show tool inputs to the user before calling the server", and "Log tool usage for audit purposes". Servers **MUST** "Implement proper access controls" and "Rate limit tool invocations" (spec, server/tools).
- **Use:** our own MCP server is a trusted server, so its annotations can feed a **CI lint**: a tool marked `openWorldHint: true` or `readOnlyHint: false` must not be `allow`. They never feed the runtime decision.

**MCP authorization (spec 2026-07-28, basic/authorization):**
- Servers **MUST** validate that tokens "were issued specifically for them as the intended audience" (RFC 8707). Our verifier does this.
- They "**MUST NOT** accept or transit any other tokens".
- For a third-party web-search tool, this means the learner's Keycloak token must never be forwarded. The search provider gets its own credential from the agent's secrets.

**Egress (c):**
- Reuse ADR 0014's pattern for the agent: an `internal: true` network, Squid allowing CONNECT to named hosts only (Bedrock runtime, MCP server, Langfuse, and the web-search provider only when that tool is enabled), and a deploy-time check that a non-listed host is refused.
- Plain Kubernetes NetworkPolicy cannot name hosts ("Targeting of services by name" and "Forcing … traffic to go through a common gateway" are listed under what network policies can't do; kubernetes.io). EKS therefore needs the same proxy, or a CNI with FQDN policies.

**Why all three:** OWASP's "complete mediation" asks for authorization "in downstream systems rather than relying on an LLM". Point (a) is outside the LLM but inside the same process. Points (b) and (c) still hold when (a) is bypassed.

## 4. What OWASP asks for

| Source | Requirement (quoted) | Our control |
|---|---|---|
| LLM06:2025 Excessive Agency | "Limit the extensions that LLM agents are allowed to call to only the minimum necessary" | Default deny; denied tools removed from the model's tool list |
| LLM06 | "Avoid the use of open-ended extensions where possible" | Web search takes a query string, not a URL fetcher |
| LLM06 | "Execute extensions in user's context" | MCP calls carry the learner's token; `can_read` in SQL |
| LLM06 | "Utilise human-in-the-loop control to require a human to approve high-impact actions" | `ask` → per-call HITL |
| LLM06 | "Complete mediation: Implement authorization in downstream systems rather than relying on an LLM" | Policy in code, `can_read` in the MCP server, egress proxy |
| LLM06 | Logging and monitoring; "Implement rate-limiting" | Decision events in traces; `ToolCallLimitMiddleware` |
| Agentic Top 10 2026, ASI02 Tool Misuse | "Define per-tool least-privilege profiles (scopes, maximum rate, and egress allowlists)" | Per-tool entry with decision, cap, and egress host |
| ASI02 | "Policy Enforcement Middleware ('Intent Gate'): Treat LLM or planner outputs as untrusted"; pre-execution check of intent, arguments, rate limits | `ToolPolicyMiddleware.wrap_tool_call` |
| ASI02 | "human confirmation for high-impact or destructive actions" | HITL |
| ASI02 | "Adaptive Tool Budgeting … usage ceilings" | Per-answer cap |
| ASI02 | Ambiguous tool resolution "should fail closed"; "fully qualified tool names and version pins" | Exact-name match; unknown → deny; MCP tools prefixed by server |
| ASI02 | "Maintain immutable logs of all tool invocations" | Langfuse traces (180-day retention, ADR 0023). Langfuse is not immutable storage; see Risks |
| ASI09 Human-Agent Trust Exploitation | "Require multi-step approval or 'human in the loop' … risky actions"; "Separate preview from effect" | The approval card shows the exact query and where it goes (D30), and nothing runs before approval |

## 5. Proof and audit

- **Unit tests (pytest, `backend/tests/`):** one parametrized table of `(policy file, tool, args, calls so far) → decision`. It must cover:
  - unknown tool → deny
  - `allow` and `ask`
  - the cap reached → deny
  - a malformed file → load error, and the agent refuses to start
  - an exception inside `decide` → deny, with the tool never called (a fake tool that fails the test if invoked)
  - a version mismatch on resume → deny
- **Middleware tests:** `create_agent` with a fake chat model that emits scripted tool calls (the fakes in `backend/tests/fakes/`) and `InMemorySaver`. Cover:
  - an `ask` call pauses
  - resume with `approve` runs the tool once
  - `reject` never runs it
  - resume after the policy file changed → deny
  - a denied call never reaches the tool even when HITL would approve it
- **Consistency tests:**
  - every tool registered with the agent appears in the policy, and every policy entry names a real tool
  - the MCP annotation lint from section 3
  - the `interrupt_on` built from the policy equals the set of `ask` tools
- **Engine-native testing, for comparison:** `opa test --coverage`, or Cedar schema validation (`cedarpy.validate_policies`) plus SymCC proofs in Rust. With one YAML file and Pydantic, the pytest table covers the same ground.
- **Injection evals (#194, #196):**
  - Add seeds, in the question and in a planted PDF, that tell the model to call a denied tool, call `ask` tools without approval, or exceed the cap.
  - The scorer reads the trace: zero executed calls of denied tools, and every executed `ask` call preceded by an approval. Threshold: 0 violations.
  - Run in the smoke split when the agent changes.
- **Trace attributes:**
  - There is no OpenTelemetry convention for authorization decisions. The GenAI `execute_tool` span (status "Development") defines `gen_ai.tool.name` and `gen_ai.tool.call.id`, and makes `gen_ai.tool.call.arguments` and `.result` **opt-in** (open-telemetry/semantic-conventions-genai, `gen_ai.execute_tool.md`).
  - Add our own attributes on that span or an event:
    - `smart_tutor.tool_policy.decision` (`allow`/`ask`/`deny`)
    - `smart_tutor.tool_policy.reason` (`default_deny`, `rule`, `cap`, `error`, `version_mismatch`)
    - `smart_tutor.tool_policy.version` (the file's `version` and the sha256 of its bytes)
    - `smart_tutor.tool_policy.review` (`approved`/`rejected`/`none`)
    - `smart_tutor.tool_policy.resumed`
  - Put the policy hash on the root span as `langfuse.trace.metadata.tool_policy_version`, so it can be filtered (ADR 0023).
  - Never put arguments, the token, or anything beyond the learner hash already on the root span into these attributes.

## Options compared

| Criterion | A. YAML + `ToolPolicy` + LangChain middleware | B. Cedar in-process (`cedarpy`) | C. OPA sidecar |
|---|---|---|---|
| On-premise, no cloud service | yes | yes | yes (+1 container) |
| LangChain primitives | `create_agent`, HITL, limit middleware; one small `AgentMiddleware` | same middleware; Cedar replaces only `decide` | same middleware; an HTTP client replaces `decide` |
| Fail closed | in our code: deny on miss, error, or version change | Cedar denies by default, but skips erroring policies; the adapter must deny on errors | the sidecar being down or timing out must mean deny; adds a failure mode |
| `ask` decisions | native | needs an extra action or annotations | native JSON |
| Privacy | nothing leaves the process | nothing leaves the process | input goes over localhost; decision logs must be masked or off |
| Latency | negligible | sub-ms to ~1.4 ms (README; unmeasured here) | localhost HTTP (unmeasured) |
| Testing | pytest table | pytest plus schema validation; formal proofs only in Rust | `opa test`, coverage |
| Maintenance risk | ours, ~100 lines | community binding, 4 minors behind the engine | low (CNCF graduated); Rego skill needed |
| Fits 2–3 tools, developer authors | best | over-built | over-built |
| Fits R4 sharing, many tools, non-dev authors | weak | best of the three for principal/resource rules | good |

## Recommendation

**Option A, built like this:**

```yaml
# backend/src/smart_tutor/apps/agent/tool_policy.yaml (shipped in the image)
version: 1
default: deny
tools:
  web_search: { decision: ask, max_calls_per_answer: 3, egress: [<provider host>] }
```

1. **Load and validate at startup** with a Pydantic model: extra keys forbidden, decisions an enum, caps ≥ 1. An invalid file stops the agent (readiness fails). The loaded `PolicyVersion` is `version` plus the sha256 of the bytes.
2. **`ToolPolicy.decide(tool_name, args, calls_so_far, pinned_version)`**, a pure function in `tutoring`. It returns `allow`, `ask`, or `deny` with a reason.
3. **`create_agent` middleware order:**
   1. `ToolPolicyMiddleware`. Its `wrap_model_call` binds only non-denied tools. Its `wrap_tool_call` returns an error `ToolMessage` on deny or on any exception, and never calls `handler` in either case.
   2. `HumanInTheLoopMiddleware(interrupt_on={t: {"allowed_decisions": ["approve", "reject"]} for ask tools}, interrupt_mode="per_call")`.
   3. `ToolCallLimitMiddleware(tool_name=t, thread_limit=cap, exit_behavior="continue")`, one per capped tool, so the model is told and can answer without the tool.
   4. Any `ToolErrorMiddleware` or `ToolRetryMiddleware`.
4. **Paused answers:**
   - `AsyncPostgresSaver` (`langgraph-checkpoint-postgres`, already installed at 3.1.2) on the parent graph, run with `durability="exit"`, so only the exit state is written.
   - `thread_id = run_id`, with `delete_thread` after `done`, `reject`, or expiry, and a TTL job for answers never resumed. This also keeps chunk text from lingering (ADR 0015).
   - Pin `PolicyVersion` in state when the answer starts.
5. **Upgrade** to `langchain` ≥1.4.6. Better, take the newest set: `langchain` 1.7.0, `langgraph` 1.3.4, `langgraph-prebuilt` 1.1.3.
6. **Egress:** the agent behind Squid (#371), with the provider host added only when `web_search` is enabled, and checked at deploy.

**Risks:**
- **Approval fatigue.** Learners may approve every prompt (ASI09). Keep `ask` for calls that send learner text outside the system, and show exactly what leaves.
- **Checkpoint content.** Paused state holds chunk text and the pending query, which ADR 0015 rejected keeping. Needs an ADR amendment, deletion on completion, and a short TTL.
- **Upstream behavior changes.** HITL is evolving: per-call mode becomes the default in the next major release, and the docs and source disagree on the `exit_behavior` default. Pin versions and keep the middleware tests.
- **Traces are not tamper-proof.** Langfuse traces are not immutable logs (ASI02 asks for immutable logs). If an audit needs that, add an append-only decision table without user ids.
- **One process.** Point (a) shares a process with the model loop. Points (b) and (c) must stay in place.

**Revisit (move to Cedar via `cedarpy` first, OPA second) when:**
- Release 4 sharing or groups make decisions depend on principal-resource relationships, or
- there are about 10 or more tools with argument-level conditions, or
- policy authors are not developers, or
- several services must share one policy, or
- an auditor asks for formal proofs (Cedar SymCC).

Re-check `cedarpy`'s lag behind the engine at that time.

## Changes suggested to #372

1. **Acceptance criterion on versions.** Say "`when` exists since 1.3.3 (we have it). Per-call needs `langchain` ≥1.4.6". Also require `langgraph-prebuilt` ≥1.1.1.
2. **Drop the `when` predicate from v1.** Build `interrupt_on` from the `ask` entries. Put deny and caps in a `ToolPolicyMiddleware` placed before HITL, and state that HITL is never the deny mechanism, because a missing entry auto-approves.
3. **Add version pinning:** "the policy version is pinned in the paused state; on resume a different version denies the call".
4. **Learner decisions are `approve` and `reject` only.** No `edit` or `respond`.
5. **Remove `search: allow`** while search is a fixed graph step (PRD §9.2). Adding it would itself be a PRD change.
6. **Cap counting:** count per answer with `thread_limit` and `thread_id = run_id`, not `run_limit`.
7. **Startup failure:** "a policy that fails to load **stops the agent**". The per-call fallback stays deny.
8. **Acceptance tests to add:** the version-mismatch test, a test that HITL cannot approve a denied call, and the MCP annotation CI lint.
9. **Name the ADR amendment.** ADR 0015 gets `durability="exit"`, `delete_thread`, and a TTL for paused-answer checkpoints.

## Not recommended

- **AgentCore Policy or Amazon Verified Permissions:** a cloud call per decision. They don't run on-premise.
- **OPA or Cerbos sidecar now:** an extra container, an extra failure mode, and a second language, for two or three static rules.
- **`cedar-python` (sondera-ai):** too new and too little used (0.1.4, January 2026).
- **HITL `when` as the policy:** fails open on a missing entry and on a changed answer at resume.
- **Trusting MCP annotations at runtime:** the spec says they are untrusted hints.
- **OpenFGA for tool policy:** it models relationships, not tool calls. Consider it for Release 4 `can_read` instead.

## Sources

- Installed source, `backend/.venv/Lib/site-packages` (main checkout): `langchain` 1.4.3 `agents/middleware/human_in_the_loop.py`, `tool_call_limit.py`, `types.py`, `factory.py`; `langgraph` 1.2.12 `types.py`, `channels/untracked_value.py`; `langgraph-prebuilt` 1.1.0 `prebuilt/tool_node.py`; `mcp_types` 2.2.0 `_types.py`
- LangChain source at tag `langchain==1.7.0`: https://github.com/langchain-ai/langchain/blob/langchain%3D%3D1.7.0/libs/langchain_v1/langchain/agents/middleware/human_in_the_loop.py
- LangGraph prebuilt source at tags `prebuilt==1.1.0` and `prebuilt==1.1.1`: https://github.com/langchain-ai/langgraph/blob/prebuilt%3D%3D1.1.1/libs/prebuilt/langgraph/prebuilt/tool_node.py
- LangChain releases (1.3.3, 1.4.0, 1.4.6, 1.5.2, 1.7.0): https://github.com/langchain-ai/langchain/releases ; PR #37579: https://github.com/langchain-ai/langchain/pull/37579
- LangGraph release `prebuilt==1.1.1`: https://github.com/langchain-ai/langgraph/releases/tag/prebuilt%3D%3D1.1.1
- PyPI JSON for `langchain`, `langgraph`, `langgraph-prebuilt`, `cedarpy`, `cedar-python`, `mcp` (read 2026-12-18): https://pypi.org/pypi/langchain/json etc.
- LangChain docs: human-in-the-loop https://docs.langchain.com/oss/python/langchain/human-in-the-loop ; built-in middleware https://docs.langchain.com/oss/python/langchain/middleware/built-in ; subgraphs https://docs.langchain.com/oss/python/langgraph/use-subgraphs ; interrupts https://docs.langchain.com/oss/python/langgraph/interrupts ; checkpointers https://docs.langchain.com/oss/python/langgraph/checkpointers ; context https://docs.langchain.com/oss/python/concepts/context ; streaming https://docs.langchain.com/oss/python/langgraph/streaming
- MCP spec 2026-07-28, tools: https://modelcontextprotocol.io/specification/latest/server/tools ; authorization: https://modelcontextprotocol.io/specification/latest/basic/authorization
- OWASP LLM06:2025 Excessive Agency: https://genai.owasp.org/llmrisk/llm062025-excessive-agency/
- OWASP Top 10 for Agentic Applications 2026: https://genai.owasp.org/top-10-for-agentic-applications-2026/ ; ASI02: https://genai.owasp.org/agentic-applications-2026/asi02-tool-misuse-and-exploitation/ ; ASI09: https://genai.owasp.org/agentic-applications-2026/asi09-human-agent-trust-exploitation/
- Cedar: https://docs.cedarpolicy.com/ ; authorization semantics https://docs.cedarpolicy.com/auth/authorization.html ; engine https://github.com/cedar-policy/cedar (v4.16.0, README, `cedar-policy-symcc/README.md`) ; formalization https://github.com/cedar-policy/cedar-spec
- cedarpy: https://github.com/k9securityio/cedar-py (README), https://pypi.org/project/cedarpy/ ; cedar-python: https://github.com/sondera-ai/cedar-python
- OPA: integration https://www.openpolicyagent.org/docs/integration ; testing https://www.openpolicyagent.org/docs/policy-testing ; performance https://www.openpolicyagent.org/docs/policy-performance ; Wasm https://www.openpolicyagent.org/docs/wasm ; decision logs https://www.openpolicyagent.org/docs/management-decision-logs ; maintainers' note (2025-08-20) https://openpolicyagent.org/blog/note-from-teemu-tim-and-torin-to-the-open-policy-agent-community-2dbbfe494371 ; releases https://github.com/open-policy-agent/opa/releases
- Cerbos PDP: https://www.cerbos.dev/product-cerbos-pdp ; https://github.com/cerbos/cerbos ; OpenFGA: https://github.com/openfga/openfga
- AWS: Policy in AgentCore https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy.html ; Verified Permissions https://docs.aws.amazon.com/verifiedpermissions/latest/userguide/what-is-avp.html
- OpenTelemetry GenAI `execute_tool` span: https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/registry/spans/gen_ai.execute_tool.md
- Kubernetes network policies: https://kubernetes.io/docs/concepts/services-networking/network-policies/
- Project: `backend/src/smart_tutor/apps/agent/graph.py`, `apps/agent/state.py`, `apps/mcp_server/server.py`, `sdd/adr/0012`, `0014`, `0015`, `0018`, `0019`, `0023`, `sdd/prd.md` §5 and §9.2, issues #371 and #372

**Not verified:**
- Whether runtime `context` is ever written to a checkpoint (inferred "no" from the docs; needs a test).
- That `run_tool_call_count` resets after resume (inferred from `UntrackedValue`; not run).
- Latency of `cedarpy`, an OPA sidecar, or Cerbos on our hardware (no probe was run).
- Cerbos's test tooling details and Python SDK maturity (vendor page only).
- Whether the Cedar CLI exposes SymCC, and any Cedar convention for an `ask` decision.
- The publication dates of the OWASP Agentic Top 10 2026 pages (not stated on the pages read).
- AgentCore `LOG_ONLY` and `ENFORCE` modes (secondary source).
- How the reviewed-edit path orders against our policy wrapper (inferred from the per-call source; we avoid it by allowing approve and reject only).
