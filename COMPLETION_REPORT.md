# SKYWARD completion report

Dated 2026-12-22. Self-audited by the builder in the same session; no independent reviewer took part. Every figure below comes from the commands in section 4, whose raw output is in `docs/verification/`.

## 1. Executive verdict

**Status: demo-ready for the offline demo. Not a pilot candidate.** This is a readiness judgment, not a certification of security or reliability.

Works end to end, verified on Linux: import files → preview, correct, commit → scenario → six-step replay with live events → decision with evidence → brush, what-if and boundary replays → offline Ask with evidence links and preview → human review bound to the data → export (Markdown, HTML, CSV, JSON) → presenter redaction → reset. Through the API, the browser UI and the export.

Modes: offline verified. Bounded automation verified for its two allowlisted steps. Assisted mode is built but has only run with a scripted stand-in.

Top unresolved risks:
1. **Assisted mode has never met a live model.** Critical requirement SKYWARD-03 (R-10.1) is unverified. The adaptive runs on record are a scripted policy.
2. **Access control is bearer tokens with no expiry, revocation or rate limit.** Tenant and role checks pass their tests, but this is not fit for an exposed deployment.
3. **Only Linux was exercised.** Windows scripts, Docker Compose, CI and PostgreSQL were written and never run. The capacity model is also simple, and the benchmark that favours it is synthetic and shares its assumptions.

## 2. Scope and completion

Register: `docs/requirements_register.json`, 74 requirements, written before implementation. No requirement was removed or added afterwards. Statuses: `docs/REQUIREMENTS_MATRIX.md`.

| Level | N | Implemented I | Verified V | Partial | Missing | Failed | Blocked | Not run |
|---|---|---|---|---|---|---|---|---|
| Critical | 10 | 9 | 9 | 1 | 0 | 0 | 1 | 0 |
| Core | 59 | 54 | 50 | 5 | 0 | 0 | 3 | 2 |
| Enhancement | 5 | 3 | 3 | 2 | 0 | 0 | 0 | 2 |
| **All** | **74** | **66** | **62** | **8** | **0** | **0** | **4** | **4** |

- Implementation coverage I/N = 66/74 = 89.189…%
- Verified coverage V/N = 62/74 = 83.783…%

These are counts of requirements, not measures of code quality or accuracy. "Verified" means fully implemented and its checks passed in the environment named in the matrix; many of those rows carry a stated limitation. "Blocked" and "not run" columns count verification status and overlap with "partial".

Blocked (need a live model or credentials): R-4.5, R-7.2, R-10.1, R-10.3. Not run: R-2.1 (competitor comparison), R-5.10, R-5.17, R-8.6 (Docker, PowerShell, CI). Partial implementation: R-2.1, R-5.5, R-5.10, R-5.15, R-5.17, R-7.3, R-8.4, R-10.1.

Optional integrations not executed and not counted as verified: PostgreSQL, Groq, Ollama, Hugging Face, an OMNI adapter (not written; no runtime was available).

## 3. Functional inventory

| Feature | Code | Tests | State |
|---|---|---|---|
| Budget arithmetic | `backend/skyward/engine/budget.py` | `test_acceptance_independent.py` (21) | real, exact decimals |
| Capacity replay, percentiles, cost, burst guard | `engine/telemetry.py`, `services.py` | `test_telemetry_math.py`, `test_api_flow.py` | real, simple model |
| Ingestion | `ingest.py` | `test_api_flow.py` ingestion tests | real; CSV/JSON only |
| Runs, events, step-through, resume | `runs.py`, `api.py` | idempotency, events, recovery tests | real; crash simulated by editing the database |
| Roles and tools | `tools.py` | role-tool and trace tests | real; single process |
| Ask, offline | `ask.py answer_offline` | API and browser | real, keyword-routed rules |
| Ask, assisted | `ask.py answer_assisted`, `llm.py` | `test_assisted.py` | **scripted stand-in and mocked transport only** |
| Review and approvals | `api.py approve` | stale, expiry, role tests | real |
| Exports | `exports.py` | API and browser download | real |
| Presenter view | `security.hide_sensitive` | API and browser | real; key-name based |
| Theme studio | `frontend/src/theme.ts`, `studio.tsx` | 40 token tests, browser | real |
| Demo data | `backend/skyward/demo_data/*.csv` | `test_runtime_isolation.py` | **hardcoded synthetic inputs**; outcomes are computed |

Placeholders and stubs: none in the runtime. There are no TODO markers, disabled routes or mocked data paths in `backend/skyward` or `frontend/src`. Things that are thinner than they sound: the five "agents" are functions; "connect" means file upload; the monitor checks deployment markers only; rollback criteria are generated text; bounded automation has two actions.

## 4. Test and build evidence

No baseline existed (new repository). Final run: 2026-12-22 11:10 UTC, Linux x86_64, Python 3.13.18, Node 22.23.5, Chrome for Testing 158, fresh virtualenv, no `SKYWARD_*` variables, working tree without commits (`docs/verification/environment.txt`). Command: `./scripts/verify.sh`.

| Command | Result | Exit | Log |
|---|---|---|---|
| `pip install -r backend/requirements-dev.txt` (new venv) | installed | 0 | `clean_install.log` |
| `ruff check .` | clean | 0 | `ruff.log` |
| `mypy skyward --ignore-missing-imports` | **43 errors in 6 files** | 1 | `mypy.log` |
| `pytest -v` (backend) | collected 70: 70 passed, 0 failed, 0 skipped, 0 xfailed, 0 errors | 0 | `pytest.log` |
| critical subset repeated (isolation, recovery, stale, roles, idempotency, failed step) | 6 passed | 0 | `pytest_repeat_critical.log` |
| `npm ci`, `tsc --noEmit`, `vite build` | ok | 0 | `npm_ci.log`, `typecheck.log`, `build.log` |
| `vitest run` | 40 passed | 0 | `vitest.log` |
| `pytest e2e -v` (Chrome, real server) | collected 11: 11 passed, 0 skipped | 0 | `e2e.log` |
| `python scripts/benchmark.py` | ran | 0 | `benchmark.log` |

Failures met on the way and kept on record:
- First clean-environment run: 1 failed of 67 (`pytest_earlier_run_1_failed.log`). The offline-network test patched a class the test client itself uses in a clean install. The test was changed to block sockets instead; the assertion was not weakened.
- Defects found by tests and fixed: numeric overflow on huge exponents; timezone mismatch that marked complete telemetry as incomplete; a route pattern that shadowed `/ask`; presenter view leaking identifiers through diff rows; a secret column surviving in the stored original; over-eager secret masking of the key `max_passing_failures`; verifier missing a contradiction when the model skipped the budget tool; a request made with a stale session after switching member.
- Defect found by looking at screenshots: controls were captured half-faded between themes. Theme changes now apply in one frame and a rendered-contrast check on real controls was added.

Platforms: **Linux** all of the above. **Windows** nothing was run; `scripts/*.ps1` and `push_to_github.bat` are unverified. **Docker** not run.

Reproduce the acceptance case by hand: `./scripts/demo.sh`, open the demo, read 10,000 / 99.9% / 20%, "Reject the cheaper option", 15 against 10 allowed; Configuration diff shows 99.95% and 99.85%; Change review → Download .md. A sample export is at `docs/verification/exported_change_review.md`. Negative cases: `test_adversarial_inputs_are_refused_not_guessed` (14 inputs), `test_adversarial_uploads_and_inputs`, `test_missing_dependency_fx_and_prices`.

## 5. AI and provider report

| Provider | Adapter | Configured | Live-verified | Tested how |
|---|---|---|---|---|
| Hugging Face router | yes | no | **no** | mocked HTTP transport |
| Groq | yes (same adapter, different base URL) | no | **no** | base URL only |
| Ollama | yes | no | **no** | availability logic only |
| Replay provider | yes | tests only | n/a | scripted responses, labelled `replayed_model` |

No request was sent to any model. Measured live requests, tokens, latency and cost: none. Live LLM behaviour is **untested**.

Deterministic (no AI): all arithmetic, replay, cost, completeness, drift check, hypothesis scoring, option enumeration, rollback text, offline Ask, the verifier. Intended for a model: choosing which read-only tool to call next and wording the answer. Scripted simulation: the "policy" in `test_assisted.py` that produced `docs/verification/assisted_contrast_runs.json`. It shows three different tool sequences (four tools on the original case, three after the input changed to 10 failures, one when telemetry is incomplete), the verifier raising four kinds of challenge, tool denial outside the role, and step and token ceilings. It says nothing about how a real model behaves.

Failure handling on the mocked transport: timeouts and 5xx/429 retried twice then a 30-second cooldown; 4xx and malformed responses not retried; Ask falls back to the offline answer and says why; unknown price gives cost "unknown". Secrets in questions and configuration did not reach the request body in the test. A running Ask cannot be cancelled.

## 6. Differentiator evaluation

Acceptance fixture: inputs and expected values from `spec/ACCEPTANCE_CASE.json`, read only by tests. Observed: allowed 10, savings 20, baseline 99.95, candidate 99.85, decision reject, through unit, API, browser and export. Pass at 10 and fail at 11 observed. The demo reaches the same totals from imported CSV files through ingestion, FX conversion, pricing and replay.

Benchmark against utilization-only sizing: `docs/benchmark/README.md`. Synthetic, seed 20261221, 300 examples, 2,509 proposals. Shipped rule rejected 1,911 of 1,911 unsafe proposals against 1,866 for the baseline, and accepted 440 of 598 safe ones against 348. The first engine version did worse than the baseline (1,753) and was changed. Cause ranking 76 of 90 against 27 of 90.

Do the results support the client benefit? Only weakly. They show the mechanism works on data built from the same assumptions. They do not show it on real telemetry, and no saving was measured anywhere. No ROI figure is offered.

## 7. UI and UX audit

| Reference | Built | Deviations |
|---|---|---|
| 01 Service reliability | `views.tsx Reliability` | Incident waterfall and topology were added and placed first (the brief requires them; the image shows only budget blocks). Budget blocks follow, with hatching for blocks over the line. Seven navigation items instead of three. Header adds workspace switcher, Presenter and Appearance. Decision note includes a status pill. |
| 02 Configuration diff | `views.tsx ConfigDiff` | Same four-row table. Adds boundary replays, a what-if form, options considered, cost items and hypotheses. Wording "Cost (USD)", "Save $20.00", "-5 failures". |
| 03 Change review | `views.tsx Review` + `studio.tsx` | Same sheet and studio layout. Adds evidence links, rollback criteria, human review, exports and history. Studio has more controls than the image. |

Theme matrix: 6 presets × light/dark × normal/high contrast = 24 variants pass 17 token-pair contrast checks each (`theme.test.ts`); native swatches are used unchanged. In the browser, 12 preset/scheme combinations were switched with a review open, each with a contrast check on rendered controls. Screenshots: 21 files in `docs/screenshots/` (3 pages × 390/768/1440, 12 theme shots). The author looked at 3 of them; the rest were only checked by the automated overflow and contrast assertions.

Navigation: all seven pages work. Animation provenance: step list changes come from stored checkpoints and streamed events; chart transitions follow data changes; there is no timer-driven or decorative animation. The 0.25 s step delay exists only in the browser test configuration.

Known visual and accessibility defects:
- At 390 px the charts scale down and their labels are too small to read; the data tables are the usable alternative.
- Compact density reduces controls to 34 px high, below a comfortable touch target.
- Scroll position moved by 1 px between presets in the test.
- Topology layout is a simple layered placement and will overlap on larger graphs.
- No screen-reader testing. Focus order was not audited. System colour scheme, type-size slider, spacious density, "reduced" motion, theme undo and JSON import were not driven in the browser.
- Aesthetic quality is a matter of opinion; the screenshots are there to judge.

## 8. Operational and security readiness

Permissions and isolation: capability table per role on every route; all rows filtered by workspace; tested with guessed ids across three workspaces and five roles. Persistence: SQLite in WAL mode, 15 tables, one Alembic migration applied by the tests and at startup; downgrade never run. Idempotency: per-workspace key on run creation, including the race path (the race itself is not tested). Recovery: runs left running are marked interrupted at startup and resume from the last checkpoint. Secrets: provider key from environment only, absent from `repr`, errors and logs; imported secrets masked. Logging: unhandled errors log type and a redacted message. Threat model and gaps: `docs/threat_model.md`.

Deployment and installation, separately from tests: a clean virtualenv install, `npm ci`, build and server start worked on Linux. `scripts/demo.sh` itself was not executed end to end (its steps were, through `verify.sh` and the browser test fixture). Docker image and Compose file were never built.

## 9. Known gaps and remediation

**Critical**
1. Assisted mode unverified with a live model. `ask.py`, `llm.py`. Cause: no credentials. Fix: run the continuation prompt in `STATUS.md`. Accept when two live traces show different tool sequences before and after the input change and the verifier output is saved. Effort: about an hour with a key, more if the model does not follow the JSON protocol (uncertain).

**Major**
2. Token auth without expiry or revocation. `api.py caller`, `models.User`. Fix: expiry column, revoke endpoint, hashed-token rotation, rate limit. Accept with tests for expired and revoked tokens returning 401.
3. Windows, Docker, CI unexecuted. Fix: run `scripts\demo.ps1`, `docker compose up --build`, push and watch the workflow. Accept when each log is added to `docs/verification/`.
4. PostgreSQL unexecuted. Fix: run the suite with `SKYWARD_DATABASE_URL` pointing at PostgreSQL. JSON columns and the unique constraints are the likely trouble spots.
5. `mypy` 43 errors. Mostly unchecked `db.get()` results in `api.py`. Fix: narrow the optionals. Accept at exit 0.
6. Capacity model. `engine/telemetry.py`. No queueing, retries or latency; burst check needs `peak_rpm`. Accept only against real telemetry with known outcomes.

**Minor**
7. Ask suggestions ignore the selected service and window (`ask.py suggestions`).
8. Charts unreadable at 390 px (`charts.tsx`): render a compact variant.
9. Compact density touch targets (`theme.ts` density table).
10. Exports other than HTML are unthemed; HTML uses the preset's native scheme only.
11. Offline, loading and retry states untested; client reconnect untested.
12. No cancellation of a running Ask.
13. Demo workspaces are never cleaned up.
14. Competitor comparison test not run (`docs/competition.md`).

Cannot be assessed with what was available: real-model behaviour, real telemetry accuracy, Windows behaviour, buyer demand.

## 10. Reproduction and handover

```bash
./scripts/setup.sh                 # install and build
./scripts/demo.sh                  # run; open http://127.0.0.1:8000
./scripts/verify.sh                # every check, logs to docs/verification/
python scripts/build_evidence.py   # regenerate matrix, OpenAPI, sample trace
python scripts/benchmark.py        # benchmark
```

Demo reset: Settings → Reset workspace (`POST /api/workspace/reset`). Export: Change review → Download (`GET /api/runs/{id}/export?format=md|html|csv|json`). Matrix: `docs/REQUIREMENTS_MATRIX.md`. Logs: `docs/verification/`. 90-second script: `docs/demo_script.md`.

Continuation prompt for the first unverified critical item is in `STATUS.md`. For an independent audit, give a fresh session this repository and `spec/CLAUDE_INSTRUCTIONS.md` and use its audit prompt.
