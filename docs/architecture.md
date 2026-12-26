# Scope and architecture

**Scope.** One workflow: decide whether a cheaper configuration may replace the current one, with evidence, and export the review. Inputs are files. Nothing is deployed, provisioned or messaged.

```
 Browser (React + TS)                       FastAPI process                               SQLite (WAL) / PostgreSQL*
 ┌──────────────────────┐  bearer token   ┌────────────────────────────────────────┐   ┌───────────────────────────┐
 │ Reliability  Diff    │ ──────────────► │ api.py   auth, roles, tenant filter    │   │ workspaces, users         │
 │ Review  Runs         │ ◄── SSE ─────── │  ├ ingest.py  preview/correct/commit   │──►│ imports(raw) → import_rows│
 │ Evidence  Import     │                 │  ├ services.py compute / brush / diff  │   │   → facts (derived)       │
 │ Settings + Studio    │                 │  │    └ engine/ budget.py telemetry.py │   │ scenarios → runs          │
 │ theme.ts (tokens)    │                 │  ├ runs.py   worker thread, checkpoints│   │   → run_steps, run_events │
 └──────────────────────┘                 │  ├ tools.py  role → tool allowlist     │   │   → traces, evidence      │
                                          │  ├ ask.py    offline rules | model loop│   │   → proposals → approvals │
                                          │  ├ llm.py    HF / Groq / Ollama adapter│   │ asks, audit_log           │
                                          │  └ exports.py md / html / csv / json   │   └───────────────────────────┘
                                          └────────────────────────────────────────┘   * optional, not executed
```

## Data contracts

| Record | Key | Required fields and units | Source of derived values |
|---|---|---|---|
| telemetry fact | service + bucket start (UTC) | requests (count), failures (count ≤ requests); cpu_pct 0–100, peak_rpm (requests/minute) optional | import row id + transform version |
| resource limit | service + config | replicas ≥ 1, capacity_per_replica (requests/hour) | import row |
| price | sku + valid_from | price, 3-letter currency, valid_from; valid_to exclusive, open if empty | `price_usd = price × usd_per_unit` from the FX row valid at valid_from |
| fx rate | currency + valid_from | usd_per_unit > 0 | import row |
| scenario | id | direct totals, or service + window + baseline config + candidate replicas + assumptions | `input_hash = sha256(inputs + every fact read)` |
| budget result | run | allowed = floor(requests × (100 − target) / 100); success % = (requests − failures) × 100 / requests; savings % = (baseline − candidate) × 100 / baseline | `engine/budget.py`, Decimal, unrounded |
| evidence | id | kind ∈ observed, calculated, suggestion, decision; `modeled` flag | formula text in `source` |
| approval | id | input_hash, action, reviewer, expires_at | stale when the scenario hash differs |

API contracts are in `docs/openapi.json` (generated from the Pydantic models).

## Decisions

- **accept** if candidate failures ≤ allowance, cost is lower, and no recorded peak-minute rate exceeds candidate capacity. **reject** otherwise. **inconclusive** if any expected bucket is missing: no advice, no rollback text, approval refused.
- Candidate failures are modeled per bucket: recorded failures carry over, plus requests above candidate capacity. Shown as modeled everywhere.
- A run has six checkpointed steps (intake, monitor, investigate, propose, replay, review). Each step commits its checkpoint, traces and event in one transaction, so a crash loses at most the step in progress.
- Three modes. Offline: rules only. Assisted: a model may choose which read-only tool to call next; a verifier checks its answer against the tool results. Bounded: two allowlisted internal steps (replay on change, revoke stale approvals).

## Retention

Nothing is deleted automatically. Reset removes a workspace's imports, facts, scenarios, runs, traces, reviews and audit rows. Uploaded originals stay in the database until reset. No logs contain request bodies.
