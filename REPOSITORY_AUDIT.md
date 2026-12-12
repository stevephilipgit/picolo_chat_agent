# Repository Duplication and Maintainability Audit

## Source of truth

The canonical project is this `picolo-agent` repository. The outer workspace
contains a Git wrapper whose `picolo-agent` entry is a gitlink without a
`.gitmodules` mapping, plus the supplied `New folder/` reference materials.
Inside that reference folder, `picolo-agent-customer-demo-v2/` is a copied
implementation. The current startup scripts, tests, and operator/customer
workflows all target this repository. The reference copy is not imported,
mounted, packaged, or launched by this project's code.

The outer workspace had uncommitted/untracked state during this audit:
modified `picolo-agent` gitlink and untracked `New folder/`, `data/`, `evals/`,
and `Picolo_customer_demo_handoff.zip`. Those paths were not removed or
overwritten. The nested canonical repository itself began clean.

## Version and duplication matrix

| Area | Implementation A | Implementation B | Actual runtime usage | Decision |
|---|---|---|---|---|
| Frontend | `ui/storefront.html` + `storefront.js` | `ui/operator.html` + `operator.js` | `/` and `/operator`, served by `agent.api` | Keep as distinct customer and support workflows in one source tree/API. |
| Engineering UI | `ui/index.html` + `app.js` | Operator conversation UI | `/ui/` is mounted by the same agent app; it runs direct tickets and exposes node diagnostics, while `/operator` handles persistent customer conversations | Keep and name it the engineering workbench. Its direct graph-run capability is not present in the conversation inbox. Shared approvals/call inspection use the same API, not duplicated backend logic. |
| Backend entry point | `agent.api:app` | `mock_server.main:app` | `scripts/dev_servers.py` starts both on ports 8081 and 8000 | Keep both; agent API and mock integration service are separate service boundaries, not competing agent apps. |
| Agent API routes | Decorators inside `agent/api.py:create_app` | Mock domain routers in `mock_server/routers/` | Agent app registers one set of customer, operator, ticket, approval, trace, and scorecard paths; mock app includes its domain routers once in `mock_server/main.py` | Keep one route owner per service. Root `/` and `/shop` intentionally alias the storefront handler. |
| Agent orchestration | `agent/graph.py:GraphRuntime` | Same flow called by direct ticket API and conversation API | Both paths call `runtime.process`; approvals resume the same graph via `resume_approval` | Keep the single graph. Customer chat does not introduce another policy or action engine. |
| Policy and guardrail | `agent/policy_engine.py` and `agent/nodes/guardrail.py` | Markdown policy docs and LLM decision node | Policy engine determines the permitted outcome; guardrail checks write safety; decision model can preserve/escalate | Keep these layers: they have different responsibilities, not duplicate business rules. |
| Persistence | Agent-owned SQLite (`ApprovalStore`, `RunStore`, `ConversationStore`, LangGraph checkpoint) | Mock-owned SQLite (`mock_server.db`) | Agent records share its configured database path; mock records and call log use the mock database path | Keep separate files/service ownership. Multiple agent table owners initialize separate schemas in the same configured agent database. |
| Mock integrations | `mock_server/main.py` and domain routers | `agent/tools/read.py`, `agent/tools/write.py` | Agent tools call the mock HTTP API; only action/reply nodes use write tools | Keep one mock implementation and typed agent clients. |
| Seed data | `mock_server/seed.py` | Per-scenario setup in `evals/run.py` | Mock seed establishes reusable base data; eval harness adjusts isolated scenario evidence before a run | Keep; the eval setup is a fixture overlay, not a second production seed. |
| Tests/evaluation | `tests/` pytest suite | `evals/run.py` + scenario fixtures | Pytest exercises modules and HTTP workflows; eval runner measures 40 cases | Keep both entry points: automated regression tests and measured scenario evaluation serve different purposes. |
| Dependencies/build | `requirements.txt` | No JS package manifest or build config | Python requirements drive both services; UI is vanilla JS and served directly | Keep one Python manifest; no frontend dependency or build system is needed. |
| Reference v2 | Supplied copy at `New folder/picolo-agent-customer-demo-v2/...` | This canonical project | No imports, scripts, Docker config, or Git tree points runtime at the v2 copy | Preserve as reference material outside the canonical repository; do not package or launch it. |

## Consolidation changes

- Removed unused `hashlib`, `secrets`, and the unused `DemoScenario` model from
  `agent/api.py`; conversation token cryptography is owned by
  `agent/conversations.py`.
- Added app-lifespan cleanup for an app-owned `GraphRuntime`; injected runtimes
  remain caller-owned. A temporary-database startup check found and verified
  this shutdown fix.
- Removed `python-dotenv` from `requirements.txt`. Runtime startup uses the
  tested stdlib loader in `scripts/dev_servers.py`; no project module imports
  `dotenv`. `anthropic` remains because `agent/llm.py` supports that provider.
- Updated the shared development supervisor to print all three actual UI URLs.
  Both launchers still call that one supervisor.
- Updated README endpoint and UI descriptions and the architecture page map.
- Kept `/ui/` because it supplies direct ticket execution and graph diagnostics
  not present in the customer conversation operator inbox. It is explicitly
  documented as an engineering workbench, not as a competing customer app.
- Removed no data, seed, policy, integration, test, or reference source files.

## Runtime ownership and path map

```text
scripts/dev.ps1 or scripts/dev.sh
  -> scripts/dev_servers.py
      -> mock_server.main:app (:8000)
      -> agent.api:app (:8081)
          -> /              ui/storefront.html
          -> /operator      ui/operator.html
          -> /ui/           StaticFiles(ui/), default ui/index.html
          -> agent/graph.py  one LangGraph runtime
          -> agent/policy_engine.py + agent/nodes/guardrail.py
```

There is no Node package manifest, bundler, alternate API app registration, or
second agent engine in this project. Mock and agent servers intentionally use
different SQLite files and each owns its service's schema.

## Verification

Before this cleanup, the nested project was clean at `4d56363`, and its full
pytest suite had passed: `200 passed, 1 skipped, 3 warnings`. After cleanup,
the full suite and targeted lifecycle/launcher tests passed. Python compilation,
JavaScript syntax checks, temporary-database HTTP startup for both services,
route checks for all three UI pages, dependency resolution, and Git whitespace
checks passed. The existing 40-case scorecard is FakeLLM plumbing coverage,
not model-quality evidence. Exact final output is recorded in
`VERIFICATION_NOTES.md`.

## Preserved workspace state and remaining risks

This audit does not delete the outer workspace's untracked reference folder,
generated databases, eval artifacts, or existing handoff ZIP. They are outside
the canonical project checkout and remain untouched. Browser automation is not
installed, and the three UI routes have not received cross-browser visual
testing. The app remains mock-only and local; operator tokens are not
production identity or RBAC.
