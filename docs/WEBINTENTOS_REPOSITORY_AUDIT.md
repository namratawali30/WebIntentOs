# WebIntentOS Repository Audit (Phase 0 Baseline)

> **Scope & Audit Constraints:** Phase 0 repository audit prior to evolving WebIntentOS toward live-production Razorpay integration and dynamic intent-native workflow execution. Zero source files (`backend/app`, `backend/tests`, `frontend/src`) were modified during this audit, and no live or test Razorpay credentials were accessed or configured.

---

## 1. Existing Architecture

WebIntentOS is currently structured as a modular FastAPI + React + SQLite application with controlled Playwright browser automation targeting an internal mock operations portal (`/mock-operations`):

1. **Presentation Layer (`frontend/src/`)**: A React + Vite JavaScript SPA communicating with FastAPI via `frontend/src/services/api.js`. It manages JWT session state, natural-language intent submission, clarification chip prompts, explainable workflow previews, approval/rejection controls, template creation/instantiation, analytics display, and execution evidence rendering.
2. **API & Middleware Layer (`backend/app/main.py`, `backend/app/api/`)**: FastAPI application `create_app()` configuring `WEBINTENTOS_ENV`, `WEBINTENTOS_DEBUG`, `WEBINTENTOS_ENABLE_DOCS`, security headers middleware (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, route-scoped CSP for `/api/` and `/mock-operations`, HSTS on production HTTPS), optional `TrustedHostMiddleware`, `CORSMiddleware`, a global `sqlite3.Error` handler, static mounting of `mock_site` at `/mock-operations`, and routers for `auth`, `intents`, `workflows`, `executions`, `templates`, `analytics`, and `mock_ops`.
3. **Authentication & Security Controls (`backend/app/core/`)**:
   - Argon2id password hashing (`PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)`) and HS256 JWT tokens (`sub`, `jti`, `iat`, `exp`, `type="access"`) in `security.py`, validated via `HTTPBearer` and `get_current_user` (`auth_dependencies.py`) against user existence and revoked `jti` records.
   - In-memory sliding-window rate limiting (`SlidingWindowRateLimiter` with `threading.Lock`) enforced via `enforce_rate_limit()`.
   - Input sanitization (`sanitize_plain_text()` stripping control characters and rejecting `<script`, `<iframe`, `<object`, `<embed`, `<svg`, `<style`, `javascript:`, `on*=`) and strict Pydantic v2 parameter validation (`WorkflowParameterValidator`).
4. **Intent, Planning & Governance Layer (`backend/app/providers/`, `backend/app/core/`, `backend/app/registry/`)**:
   - `IntentService.parse` delegates to `RuleBasedIntentProvider` (`Asia/Kolkata` timezone), which uses deterministic regex/keyword/synonym matching to classify intent, extract date filters (`today`, `yesterday`, `last 7 days`/`latest`/`recent`, `this month`, `last month`, ISO ranges, named ranges, `Month YYYY`), customer names, and review-flag actions, while blocking destructive keywords (`refund`, `transfer`, `delete`).
   - `WorkflowService` coordinates previews, `ClarificationRequiredError` (mapped to HTTP 422), `WorkflowExplainer.build_explanation()`, and `PermissionManager` governance (`requires_approval`, `assess_risk`, `validate_workflow` blocking `UNSUPPORTED` & `RESTRICTED`, `approve`/`reject` tracking actor and timestamps, and `WEBINTENTOS_APPROVAL_TTL_MINUTES` defaulting to 60 minutes).
   - `workflow_registry.py` defines `RiskLevel` (`read_only`, `low_risk`, `high_impact`, `restricted`) across 9 registered actions (8 read-only/reporting actions plus `flag_transaction_for_review` at `high_impact`).
5. **Execution & Browser Automation Layer (`backend/app/execution/`, `backend/app/automation/`)**:
   - `ExecutionEngine` performs atomic execution reservation, step-level timing, `failed_step` tracking, `ExecutionEvidence` assembly, and error sanitization.
   - `ActionHandlers` executes Playwright interactions using strict `ALLOWED_SELECTORS`, `BrowserManager` / `navigation.py` (`is_url_allowed()` origin+path+scheme blocking and `validate_destination()` post-redirect validation), `DOMInspector` (restricted to `transactions-table` and `orders-table`), and post-action `StateVerificationError` DOM verification checks against `/mock-operations`.
6. **Persistence Layer (`backend/app/storage/`, `backend/data/`)**: Five separate SQLite WAL-mode databases accessed via parameterized queries and `contextlib.closing` (`users.db`, `workflows.db`, `executions.db`, `templates.db`, `mock_ops_reviews.db`).

---

## 2. Actual Directory Structure

Observed workspace structure:

```text
c:\Users\namra\OneDrive\webintentos\
├── backend/
│   ├── .env                         # Runtime secrets/config (untracked in git; values not read)
│   ├── .env.example
│   ├── .gitignore
│   ├── requirements.txt
│   ├── test_concurrent_execution.py # Standalone root script outside backend/tests/
│   ├── data/
│   │   ├── executions.db            # Tables: executions
│   │   ├── mock_ops_reviews.db      # Tables: transaction_reviews
│   │   ├── templates.db             # Tables: templates
│   │   ├── users.db                 # Tables: users, revoked_tokens
│   │   └── workflows.db             # Tables: workflows
│   ├── app/                         # 49 files including __init__.py
│   │   ├── main.py
│   │   ├── api/                     # auth.py, intents.py, workflows.py, executions.py,
│   │   │                            # templates.py, analytics.py, mock_ops.py (+ __init__.py)
│   │   ├── automation/              # browser_manager.py, navigation.py, dom_inspector.py (+ __init__.py)
│   │   ├── core/                    # analytics_service.py, auth_dependencies.py, exception_manager.py,
│   │   │                            # intent_service.py, parameter_validator.py, permission_manager.py,
│   │   │                            # rate_limiter.py, sanitization.py, security.py,
│   │   │                            # workflow_explainer.py, workflow_service.py (+ __init__.py)
│   │   ├── execution/               # action_handlers.py, execution_engine.py, execution_logger.py (+ __init__.py)
│   │   ├── mock_site/               # index.html, styles.css, app.js
│   │   ├── providers/               # base.py, rule_based.py (+ __init__.py)
│   │   ├── registry/                # workflow_registry.py
│   │   ├── schemas/                 # analytics.py, execution.py, intent.py, template.py, user.py, workflow.py
│   │   └── storage/                 # execution_store.py, template_store.py, user_store.py, workflow_store.py
│   └── tests/                       # 9 test files, 61 collected tests
│       ├── test_audit_fixes.py
│       ├── test_auth_and_authz.py
│       ├── test_browser_security.py
│       ├── test_database_reliability.py
│       ├── test_day5_phase3.py
│       ├── test_e2e_fullstack.py
│       ├── test_execution_integration.py
│       ├── test_hackathon_features.py
│       └── test_security_hardening.py
└── frontend/
    ├── .env.example
    ├── .gitignore
    ├── index.html
    ├── package.json
    └── src/                         # 14 files
        ├── App.jsx
        ├── App.css
        ├── index.css
        ├── main.jsx
        ├── services/
        │   └── api.js
        └── components/
            ├── AnalyticsView.jsx
            ├── AuthView.jsx
            ├── ClarificationCard.jsx
            ├── ExecutionEvidence.jsx
            ├── IntentInput.jsx
            ├── Sidebar.jsx
            ├── SuggestedWorkflows.jsx
            ├── TemplatesView.jsx
            ├── WorkflowHistory.jsx
            └── WorkflowReview.jsx
```

---

## 3. Existing Features

- **User Authentication & Session Lifecycle (`api/auth.py`, `core/security.py`, `core/auth_dependencies.py`, `storage/user_store.py`)**: Registration (`POST /api/auth/register`), login (`POST /api/auth/login`), logout (`POST /api/auth/logout` revoking JWT `jti`), and current-user lookup (`GET /api/auth/me`) using Argon2id and HS256 JWTs.
- **Natural-Language Intent Parsing (`api/intents.py`, `core/intent_service.py`, `providers/rule_based.py`)**: Deterministic intent classification, `Asia/Kolkata` relative/explicit date extraction, customer extraction, review-flag extraction, and unsupported/destructive keyword blocking (`refund`, `transfer`, `delete`).
- **Explainable Workflow Preview & Clarification (`api/workflows.py`, `core/workflow_service.py`, `core/workflow_explainer.py`, `core/exception_manager.py`)**: Generates structured workflows with `WorkflowExplanation`, raises `ClarificationRequiredError` (HTTP 422) on ambiguous/incomplete prompts, and persists workflows scoped by `owner_id`.
- **Approval & Risk Governance (`core/permission_manager.py`, `registry/workflow_registry.py`)**: Classifies actions into `read_only`, `low_risk`, `high_impact`, and `restricted`; blocks `UNSUPPORTED` and `RESTRICTED` workflows; enforces approval requirement, rejection tracking, actor/timestamp metadata, and approval TTL expiration (`WEBINTENTOS_APPROVAL_TTL_MINUTES`, default 60 minutes).
- **Controlled Browser Automation & Post-Action Verification (`automation/`, `execution/`, `mock_site/`)**: Executes permitted actions via Playwright against `/mock-operations` with strict URL/origin/path/scheme allowlists, post-redirect verification, DOM table restriction (`transactions-table`, `orders-table`), persistent transaction review writes (`mock_ops_reviews.db`), and `StateVerificationError` post-action verification.
- **Atomic Duplicate-Execution Prevention (`execution/execution_engine.py`, `storage/execution_store.py`)**: Uses SQLite `BEGIN IMMEDIATE` reservation and unique workflow execution constraints (`idx_executions_workflow_unique`) to prevent concurrent/duplicate execution (returning HTTP 409 on conflict).
- **Templates & Operational Analytics (`api/templates.py`, `api/analytics.py`, `core/analytics_service.py`)**: Owner-scoped reusable workflow templates (`POST/GET /api/templates`, `POST /api/templates/{id}/instantiate`) and summary metrics computed from SQLite stores (with an explicitly labeled 5-step/action baseline estimate).
- **React Operations Dashboard (`frontend/src/`)**: Full UI covering Auth, Intent Input, Clarification Cards with chips, Suggested Workflows, Workflow Review (Approve/Reject), Execution Evidence, Workflow History, Templates, and Analytics.

---

## 4. Verified Completed Milestones & Baseline Test Results

Based on direct execution during this audit:

- **Frontend Lint & Production Build**:
  - Command: `Set-Location frontend; npm run lint; npm run build`
  - Result: **Passed (exit code `0`)** — `eslint .` reported 0 errors; `vite build` bundled 2,269 modules (`dist/assets/index-DWNGrSgQ.css` 24.32 kB, `dist/assets/index-DBO03AOG.js` 331.27 kB) in `2.75s`.
  - Earlier supply-chain checks observed `npm audit` reporting 0 vulnerabilities and `pip check` reporting `No broken requirements found`.
- **Backend Automated Test Suite**:
  - Command: `Set-Location backend; .\venv\Scripts\python.exe -m pytest tests -v`
  - Result: **60 passed, 1 warning, 1 error in `59.87s`** (61 collected tests across 9 modules).
  - Failing/Errored Case: `tests/test_e2e_fullstack.py::test_end_to_end_hackathon_demo_flow` errored with `RuntimeError: Service did not become ready at http://localhost:59078/` (lines 34 & 155 of `test_e2e_fullstack.py`; the spawned `npm.cmd run dev` subprocess did not serve on ephemeral port `59078` within the 30-second readiness window).

**Verified Working Milestones (Pre-Razorpay / Mock-Operations Scope):**
1. Core auth, JWT `jti` revocation, Argon2id hashing, and strict `owner_id` authorization across workflows, executions, and templates.
2. Input sanitization, strict Pydantic v2 date/parameter validation, CORS/security headers, and production `/docs` suppression.
3. SQLite WAL persistence, parameterized queries, and atomic `BEGIN IMMEDIATE` duplicate-execution prevention.
4. Controlled Playwright browser execution against `/mock-operations` with origin/redirect allowlists, DOM verification, and persistent review writes.
5. Frontend lint/build cleanly passing and integrating with FastAPI endpoints.

---

## 5. Incomplete Features

Measured against the **Master Engineering Prompt (Intent-Native Execution + Live Razorpay Production Integration)**:

1. **No Razorpay Connector or Live Integration (`integrations/` absent)**:
   - No `razorpay_connector.py`, `razorpay_schemas.py`, `razorpay_errors.py`, or `razorpay_capabilities.py`.
   - No server-side merchant credential storage, validation, rotation, or log/error redaction for Razorpay `key_id` / `key_secret` Basic Auth over HTTPS.
   - No real payment reads, refund inspection, order/settlement/dispute lookups, or registered Razorpay write operations.
2. **No Dynamic Dependency-Graph Workflow Planner or Optimizer (`intent/`, `discovery/`, `planning/` absent)**:
   - `RuleBasedIntentProvider` emits static keyword-matched action lists rather than dynamically building an action dependency graph.
   - No application/merchant capability discovery (`capability_discovery.py`), live state inspector (`state_inspector.py`), shortest-valid-path optimizer (`workflow_optimizer.py`), or formal plan validator (`plan_validator.py`).
   - `RuleBasedIntentProvider` does not extract Razorpay entity IDs (`pay_*`, `rfnd_*`, `order_*`, `inv_*`), currency codes, or monetary amounts, and there is no optional structured LLM planner adapter with schema validation.
3. **No Immutable Approval Binding, Step-Up Verification, or Separation of Duties (`security/` extensions absent)**:
   - Current approval stores status, actor, and timestamp (`approved_at` with 60-minute default TTL), **without** binding a cryptographic SHA-256 hash of the canonical execution payload (`user_id`, `merchant_account_id`, `workflow_id`, `execution_id`, `action_id`, `resource_id`, `amount`, `currency`, normalized parameters, `policy_version`).
   - Any workflow creator can approve their own high-impact action; no step-up verification or policy amount/frequency caps exist.
4. **No Financial Execution Safety, Idempotency Store, or Reconciliation State Machine**:
   - Execution states cover only `running`, `completed`, and `failed` (missing `REQUIRES_RECONCILIATION`, `PARTIALLY_SUCCEEDED`, `EXPIRED`, `CANCELLED`, etc.).
   - No pre-write eligibility/balance check (e.g., verifying payment capture status and remaining refundable balance before initiating a refund), no persisted idempotency keys, and no uncertain-timeout reconciliation workflow before allowing retries.
5. **No Multi-Merchant Isolation or Financial/Audit Persistence Tables**:
   - Currently scoped solely by single-user `owner_id`. Missing `merchant_accounts`, `integrations`, `approvals`, `idempotency_records`, `reconciliation_records`, `audit_events`, and `webhook_events` tables.
6. **No Webhook Receiver (`POST /api/webhooks/razorpay`)**:
   - No raw-body HMAC-SHA256 signature verification, timestamp/replay window checks, event deduplication, or asynchronous reconciliation triggers.

---

## 6. Bugs and Security Vulnerabilities

All findings below are strictly classified using observed evidence from the repository:

### CRITICAL
- **C-01: Git History Contains Tracked Virtual Environment & Bytecode (`backend/venv/`, `**/__pycache__/*.pyc`)**
  - *Location:* Git commit `7e5d970` index/history.
  - *Impact & Context:* While `backend/.env` and `*.db` are confirmed untracked, tracking `backend/venv/` and compiled `.pyc` artifacts bloats repository history and risks leaking environment artifacts across clones. Must be purged from tracking/history before production release.
- **C-02: Missing Immutable Approval Payload Binding & Financial Guardrails for Live Money Movement *(Pre-Razorpay Blocker)***
  - *Location:* `backend/app/core/permission_manager.py`, `backend/app/core/workflow_service.py`, `backend/app/execution/execution_engine.py`.
  - *Impact:* Approval currently authorizes `workflow_id` + TTL, not a canonical cryptographic hash of exact target IDs, amounts, currencies, merchant account ID, and normalized parameters. Enabling live Razorpay write actions without payload-hash binding, pre-execution eligibility verification, idempotency keys, and reconciliation handling would introduce severe financial mutation risk.

### HIGH
- **H-01: Full-Stack E2E Test Startup Failure on Windows (`RuntimeError`)**
  - *Location:* `backend/tests/test_e2e_fullstack.py` (lines 34, 155).
  - *Observed Output:* `ERROR tests/test_e2e_fullstack.py::test_end_to_end_hackathon_demo_flow - RuntimeError: Service did not become ready at http://localhost:59078/`.
  - *Impact:* The automated full-stack Playwright E2E test currently errors during Vite dev server startup (`npm.cmd run dev` on ephemeral port `59078`), leaving end-to-end UI-to-backend verification degraded in CI/local runs.
- **H-02: Single-Process In-Memory Rate Limiter**
  - *Location:* `backend/app/core/rate_limiter.py`.
  - *Impact:* `SlidingWindowRateLimiter` uses an in-memory dictionary guarded by `threading.Lock`. Rate-limit counters reset on process restart and do not coordinate across multiple worker processes in production deployments.
- **H-03: Self-Approval Allowed on High-Impact Workflows**
  - *Location:* `backend/app/core/permission_manager.py`, `backend/app/api/workflows.py`.
  - *Impact:* The same `owner_id` who creates a high-impact workflow can immediately approve and execute it without separation of duties, step-up authentication, or role-based policy enforcement (acceptable for mock read/review workflows, unsafe for live financial writes).

### MEDIUM
- **M-01: Workflow Status Does Not Advance to Terminal Execution State**
  - *Location:* `backend/app/core/workflow_service.py`, `backend/app/execution/execution_engine.py`, `backend/app/storage/workflow_store.py`.
  - *Impact:* After execution completes or fails, `WorkflowRecord.status` remains `approved` rather than transitioning through terminal/reconciliation states (while `ExecutionRecord` tracks `running`/`completed`/`failed`).
- **M-02: Split SQLite Database Files Prevent Cross-Entity Atomic Transactions**
  - *Location:* `backend/data/` (`users.db`, `workflows.db`, `executions.db`, `templates.db`, `mock_ops_reviews.db`).
  - *Impact:* Because workflows, executions, and future approval/idempotency/reconciliation/audit records sit in separate SQLite files, multi-table financial state transitions cannot share a single SQLite ACID transaction unless consolidated or coordinated via transactional boundaries.
- **M-03: Mock-Site Operational Reviews Lack Multi-Tenant Isolation**
  - *Location:* `backend/app/api/mock_ops.py`, `backend/data/mock_ops_reviews.db`.
  - *Impact:* `/mock-operations/api/reviews` stores reviews globally in `transaction_reviews` without user/tenant scoping (appropriate for the internal demo portal, but unacceptable as a pattern for live merchant endpoints).

### LOW
- **L-01: Root Test Script Outside `tests/` (`backend/test_concurrent_execution.py`)**
  - *Location:* `backend/test_concurrent_execution.py`.
  - *Impact:* Standalone concurrency check outside the pytest `backend/tests/` discovery tree; overlaps conceptually with `backend/tests/test_database_reliability.py`.

### INFORMATIONAL
- **I-01: Rule-Based Intent Engine & Static Action List**
  - *Location:* `backend/app/providers/rule_based.py`.
  - *Detail:* Deterministic regex/keyword extraction provides predictable behavior for current demo prompts, but cannot dynamically plan multi-step API + UI dependency graphs or understand Razorpay IDs/amounts without extension.
- **I-02: Analytics Time-Saved Heuristic**
  - *Location:* `backend/app/core/analytics_service.py`.
  - *Detail:* Core execution counts/statuses come directly from SQLite, while time-saved uses an explicitly labeled 5-step/action estimate heuristic.

---

## 7. Database and API Dependencies

### Existing SQLite Databases (`backend/data/`)
Verified via `sqlite3` `sqlite_master` inspection:

| Database File | Tables | Indexes |
| :--- | :--- | :--- |
| `users.db` | `users`, `revoked_tokens` | `idx_revoked_tokens_expires` |
| `workflows.db` | `workflows` (includes `owner_id`) | `idx_workflows_owner_created`, `idx_workflows_status` |
| `executions.db` | `executions` | `idx_executions_workflow_id`, `idx_executions_started_at`, `idx_executions_workflow_unique` |
| `templates.db` | `templates` | `idx_templates_owner_created` |
| `mock_ops_reviews.db` | `transaction_reviews` | *(primary key only)* |

### Existing FastAPI Endpoints (`backend/app/api/`)
- **Auth (`auth.py`)**: `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`
- **Intents (`intents.py`)**: `POST /api/intents/parse`
- **Workflows (`workflows.py`)**: `POST /api/workflows/preview`, `GET /api/workflows/{workflow_id}`, `POST /api/workflows/{workflow_id}/approve`, `POST /api/workflows/{workflow_id}/reject`, `GET /api/workflows/`
- **Executions (`executions.py`)**: `POST /api/executions/{workflow_id}`, `GET /api/executions/record/{execution_id}`, `GET /api/executions/workflow/{workflow_id}`
- **Templates (`templates.py`)**: `POST /api/templates`, `GET /api/templates`, `POST /api/templates/{template_id}/instantiate`
- **Analytics (`analytics.py`)**: `GET /api/analytics/summary`
- **Mock Ops (`mock_ops.py`)**: `GET /mock-operations/api/reviews`, `POST /mock-operations/api/reviews`

### Runtime Dependencies
- **Backend (`backend/requirements.txt`)**: FastAPI, Pydantic v2, PyJWT, `argon2-cffi`, Playwright, SQLite3 (stdlib), Uvicorn, pytest. (`pip check`: no broken requirements.)
- **Frontend (`frontend/package.json`)**: React, Vite, ESLint. (`npm audit`: 0 vulnerabilities.)

---

## 8. Duplicate or Unnecessary Modules

- **No duplicate production modules exist inside `backend/app/` or `frontend/src/`**; every router, core service, store, schema, and React component serves a distinct active responsibility.
- **Redundant / Legacy Repository Artifacts**:
  - `backend/test_concurrent_execution.py`: Standalone root script superseded by structured pytest tests in `backend/tests/test_database_reliability.py`. Should be reviewed and either integrated or removed cleanly after verification.
  - Tracked `backend/venv/` and `**/__pycache__/*.pyc` files from commit `7e5d970` should be untracked via `git rm -r --cached` (without deleting working local venv) and ignored cleanly.

---

## 9. Existing Test Coverage

- **Total Backend Tests Collected:** 61 across 9 files in `backend/tests/`:
  - `test_audit_fixes.py`
  - `test_auth_and_authz.py`
  - `test_browser_security.py`
  - `test_database_reliability.py`
  - `test_day5_phase3.py`
  - `test_e2e_fullstack.py` *(currently 1 error: Vite dev server port readiness timeout)*
  - `test_execution_integration.py`
  - `test_hackathon_features.py`
  - `test_security_hardening.py`
- **Coverage Strengths:** Auth registration/login/logout revocation, IDOR/owner-isolation enforcement, XSS/control-char sanitization, CORS/security headers, Playwright domain/redirect blocking, atomic duplicate-execution conflict (`200` + `409`), parameter validation, clarification 422 flows, and mock-site DOM state verification.
- **Coverage Gaps:**
  - Full-stack E2E browser flow currently fails to start the frontend server reliably on Windows (`test_e2e_fullstack.py`).
  - Zero tests exist for dynamic graph planning, Razorpay client auth/error mapping/redaction, merchant capability discovery, approval payload hashing, idempotency/reconciliation state transitions, or Razorpay webhook HMAC verification.

---

## 10. Compatibility Risks

1. **Preserving Existing Data & API Contracts:** `backend/data/workflows.db`, `executions.db`, `templates.db`, and `users.db` contain existing schema layouts and records. Schema migrations for Razorpay/multi-merchant/audit tables must be **additive** (or safely migrated via SQLite `ALTER TABLE` / new co-located tables) so existing workflows, executions, templates, and test suites remain 100% functional.
2. **Router & Schema Backward Compatibility:** Existing frontend components (`frontend/src/components/`) and backend tests depend on current `/api/intents/parse`, `/api/workflows/*`, `/api/executions/*`, `/api/templates/*`, `/api/analytics/summary`, and `/mock-operations` response fields. New dynamic planning, Razorpay capability, approval-hash, and reconciliation metadata must be introduced as backward-compatible fields or new versioned/scoped routes.
3. **Sync vs. Async Execution with Razorpay HTTP Calls:** FastAPI endpoints and `ExecutionEngine` must handle external Razorpay HTTPS timeouts cleanly without blocking the event loop or leaving orphaned `running` rows in `executions.db`.
4. **Windows Subprocess Handling in Playwright/Vite E2E Tests:** `test_e2e_fullstack.py` must launch and tear down Vite safely on Windows (`npm.cmd` / `node` process tree) without conflicting with background dev servers on port `5173`.

---

## 11. Files That Must Be Preserved

Do not replace or break these proven modules; extend around them incrementally:

- **Security & Auth Core:** `backend/app/core/security.py`, `backend/app/core/auth_dependencies.py`, `backend/app/api/auth.py`, `backend/app/storage/user_store.py`, `backend/app/core/sanitization.py`, `backend/app/core/parameter_validator.py`.
- **Storage & Atomic Locking:** `backend/app/storage/workflow_store.py`, `backend/app/storage/execution_store.py` (especially `BEGIN IMMEDIATE` atomic reservation), `backend/app/storage/template_store.py`.
- **Browser Safety & Verification:** `backend/app/automation/browser_manager.py`, `backend/app/automation/navigation.py`, `backend/app/automation/dom_inspector.py`, `backend/app/mock_site/`.
- **Existing Test Suite & UI Shell:** All 9 modules in `backend/tests/`, `frontend/src/App.jsx`, `frontend/src/App.css`, `frontend/src/services/api.js`, and existing UI components.

---

## 12. Recommended Changes

Evolve the existing repository incrementally across structured layers while keeping all existing routes and mock-operations capabilities working:

1. **Intent & Dynamic Planning Layer (`backend/app/intent/`, `backend/app/discovery/`, `backend/app/planning/`)**:
   - Extract structured objectives, constraints, entities (`pay_*`, `rfnd_*`, `order_*`, currency, amounts, dates), and optional LLM structured fallback behind strict schema validation.
   - Discover enabled capabilities and live state per target application (`mock_operations` and `razorpay`) and compute shortest valid dependency-ordered workflows (`action_graph.py`, `workflow_optimizer.py`, `plan_validator.py`).
2. **Razorpay Production Integration Layer (`backend/app/integrations/payments/`)**:
   - Build `razorpay_connector.py` (official HTTPS API + Basic Auth, strict timeouts, retry only on safe idempotent GETs, sensitive header/credential redaction), `razorpay_schemas.py`, `razorpay_errors.py`, and `razorpay_capabilities.py` (probing merchant-enabled capabilities without assuming feature enablement).
3. **Financial Security, Approval Binding & Policy Layer (`backend/app/security/`)**:
   - Add server-side merchant credential storage (`merchant_accounts`, `integrations`), encrypted/sealed secret handling, RBAC + separation-of-duties / step-up verification for `HIGH`/`CRITICAL` actions, amount/frequency caps, and immutable SHA-256 canonical payload approval hashes (`approvals`).
4. **Execution Safety, Idempotency & Reconciliation (`backend/app/execution/`, `backend/app/services/`, `backend/app/audit/`)**:
   - Expand execution state machine (`REQUIRES_RECONCILIATION`, `PARTIALLY_SUCCEEDED`, `EXPIRED`, `CANCELLED`), enforce pre-write state/balance verification, persist idempotency keys (`idempotency_records`), implement timeout reconciliation (`reconciliation_records`), record immutable hash-chained/structured `audit_events`, and verify Razorpay webhooks (`POST /api/webhooks/razorpay` + `webhook_events`).
5. **Test & Hygiene Fixes**:
   - Fix `backend/tests/test_e2e_fullstack.py` Vite dev server startup on Windows.
   - Clean tracked `backend/venv/` and `**/__pycache__/*.pyc` from git index and review/retire root `backend/test_concurrent_execution.py`.

---

## 13. Razorpay Integration Prerequisites

Before any live Razorpay request or write capability is activated:

1. **Server-Side Credentials Only:** Razorpay `key_id` and `key_secret` must be stored server-side per merchant account, never exposed to `frontend/`, never logged, and never committed to git.
2. **Strict Live vs. Test Isolation:** Explicitly separate environment/mode (`live` vs. `test`) at the merchant integration record level; never accept or substitute test keys in live production execution paths.
3. **Official HTTPS + Basic Auth Only:** All Razorpay API traffic must target `https://api.razorpay.com/v1/...` via HTTPS Basic Auth with strict TLS verification, bounded timeouts, and normalized error mapping (`razorpay_errors.py`).
4. **Account-Level Capability Discovery:** Dynamically probe which endpoints/features (e.g., payments, refunds, orders, settlements, invoices, disputes) are permitted on the merchant's live Razorpay account rather than assuming universal feature enablement.
5. **Risk Tiering & Immutable Approval Binding:** Classify all Razorpay reads as `READ_ONLY` and state-changing writes (e.g., refund initiation, capture, order/note updates) as `HIGH`/`CRITICAL`, requiring canonical SHA-256 payload hash binding (`merchant_account_id`, `workflow_id`, `execution_id`, `action_id`, `resource_id`, `amount`, `currency`, normalized params, `policy_version`) and verification immediately prior to execution.
6. **Pre-Write Eligibility & Reconciliation:** Verify current payment status and refundable amount from live Razorpay before executing any write; record idempotency keys and transition ambiguous network timeouts into `REQUIRES_RECONCILIATION` instead of blindly retrying money movement.
7. **Webhook Signature Verification:** Verify `X-Razorpay-Signature` HMAC-SHA256 against the exact raw request bytes and deduplicate `webhook_events` to guard against replay and out-of-order delivery.

---

## 14. Production Readiness Assessment

| Dimension | Current Status | Readiness Level | Notes |
| :--- | :--- | :--- | :--- |
| **Core Auth & Owner Isolation** | Implemented & Tested | **Strong** | Argon2id, HS256 JWT + `jti` revocation, strict `owner_id` filtering |
| **Mock Browser Automation** | Implemented & Tested | **Strong** | Origin/path allowlists, redirect checks, post-action DOM verification |
| **Security Hardening** | Implemented & Tested | **Moderate–Strong** | XSS/control-char checks, headers, CORS; in-memory rate limiter is single-process |
| **Dynamic Intent & Planning** | Static Rule-Based Only | **Early / Prototype** | Keyword-based linear steps; no dynamic dependency graph or cost optimizer |
| **Live Razorpay Integration** | Not Implemented | **Not Ready (0%)** | No Razorpay client, credential store, capability discovery, or schemas |
| **Financial Safety & Reconciliation** | Not Implemented | **Not Ready (0%)** | No payload-hash approval binding, idempotency records, or reconciliation state machine |
| **E2E Verification** | 60/61 Pass, 1 Error | **Needs Fix** | Frontend lint/build pass; `test_e2e_fullstack.py` fails Vite startup on Windows |

**Overall Verdict:** WebIntentOS is a solid, verified prototype for controlled local browser automation against `/mock-operations`, **not yet ready for live Razorpay production money movement** until Phases 1–10 (dynamic planning, secure multi-merchant credential management, Razorpay connector & capability discovery, immutable approval hash binding, idempotency/reconciliation, webhook verification, and live read-only + gated write testing) are completed.
