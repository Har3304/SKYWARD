"""Regenerates docs/openapi.json, docs/verification/sample_trace.json and docs/REQUIREMENTS_MATRIX.md."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ["SKYWARD_DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/ev.db"
from fastapi.testclient import TestClient  # noqa: E402

from skyward import cli  # noqa: E402
from skyward.api import app  # noqa: E402

cli.init_db()
(ROOT / "docs" / "openapi.json").write_text(json.dumps(app.openapi(), indent=1))
with TestClient(app) as c:
    s = c.post("/api/demo/session").json()
    h = {"Authorization": "Bearer " + s["token"]}
    run = c.get("/api/runs", headers=h).json()[0]
    c.post(f"/api/runs/{run['id']}/ask", headers=h, json={"question": "What would make the candidate pass the target?"})
    tr = c.get(f"/api/runs/{run['id']}/trace?presenter=true", headers=h).json()
    (ROOT / "docs" / "verification" / "sample_trace.json").write_text(json.dumps(
        {"note": "Offline demo run + one offline Ask, presenter redaction on. Synthetic data. actor=fixed_workflow means no model was involved.",
         **tr}, indent=1))

T = "backend/tests/"
# id: (implementation, verification, environment, evidence, test/command, limitation / next action)
S = {
 "R-1.1": ("implemented", "pass", "synthetic fixture", "backend/skyward/engine/budget.py evaluate; services.py compute", T + "test_acceptance_independent.py; test_api_flow.py::test_sky01_*", ""),
 "R-1.2": ("implemented", "pass", "synthetic fixture", "services.py rollback_plan; Proposal.rollback", T + "test_api_flow.py::test_sky01_demo_*", "Criteria are derived text; not wired to any monitoring system."),
 "R-1.3": ("implemented", "pass", "browser, offline", "frontend/src/views.tsx Reliability, Editor, Review", "e2e/test_browser.py::test_sky01_ui_*, test_edit_changes_*", ""),
 "R-1.4": ("implemented", "pass", "offline", "api.py demo_session, create_workspace; demo.py", T + "test_api_flow.py::test_fresh_workspace_is_never_seeded_*", "Demo workspaces accumulate (one per visit); no expiry job."),
 "R-1.5": ("implemented", "pass", "browser, offline", "views.tsx Runs (since previous run), Review history, stale banner", "e2e::test_step_through_*, test_edit_changes_*", "No notifications or scheduled re-check."),
 "R-2.1": ("partial", "not run", "public pages (stored copies)", "docs/competition.md", "manual: comparison test described, not executed", "No hands-on competitor test; documentation pages beyond the two cited were not read."),
 "R-3.1": ("implemented", "pass", "synthetic fixture", "ingest.py KINDS, normalise", T + "test_api_flow.py::test_demo_ingestion_*", "CSV/JSON files only; no vendor export formats."),
 "R-3.2": ("implemented", "pass", "synthetic fixture", "ingest.py parse_ts, _fx", T + "test_api_flow.py::test_timezone_*, test_sky01_demo_*", "Target currency is USD only."),
 "R-3.3": ("implemented", "pass", "unit + fixture", "engine/telemetry.py percentile, itemised_cost; engine/budget.py", T + "test_telemetry_math.py", "Cost model has two SKUs (replica_hour, lb_hour)."),
 "R-3.4": ("implemented", "pass", "offline", "models.py Scenario, Run, Trace, Proposal, Approval", T + "test_api_flow.py::test_changed_input_*", ""),
 "R-3.5": ("implemented", "pass", "SQLite", "models.py; migrations/versions/0001_schema_v1.py", "tests run through alembic upgrade (conftest.py)", "One migration; downgrade never executed."),
 "R-3.6": ("implemented", "pass", "synthetic fixture", "ingest.py preview, correct, _classify", T + "test_api_flow.py::test_demo_ingestion_*, test_sky02_missing_bucket_*", ""),
 "R-3.7": ("implemented", "pass", "offline", "ingest.py revert, reprocess; Import.raw", T + "test_api_flow.py::test_timezone_normalisation_and_reversible_reprocess", "Originals containing secret-named columns are stored with those cells masked (sha256 is of the upload)."),
 "R-3.8": ("implemented", "pass", "offline", "models.py Evidence.kind; api.py evidence", T + "test_api_flow.py::test_trace_has_roles_*", ""),
 "R-3.9": ("implemented", "pass", "unit", "engine/budget.py (Decimal); exports.py money, pct", T + "test_acceptance_independent.py::test_float_inputs_do_not_drift", "Utilisation percentages are floats (display only)."),
 "R-4.1": ("implemented", "pass", "offline", "tools.py ROLE_TOOLS, ROLE_SPEC; runs.py STEPS", T + "test_api_flow.py::test_role_tool_permissions_enforced, test_trace_has_roles_*", "Roles are functions in one process, not separate agents."),
 "R-4.2": ("implemented", "pass", "offline", "docs/verification/sample_trace.json; tools.py _trace", T + "test_api_flow.py::test_trace_has_roles_*", ""),
 "R-4.3": ("implemented", "pass", "offline", "no cloud SDK or mutating client exists in the repo", T + "test_api_flow.py::test_simulated_only_no_outbound_calls_in_offline_run", "Modeled latency is not produced at all (only modeled failures and cost)."),
 "R-4.4": ("implemented", "pass", "synthetic fixture", "security.py redact_secrets; services.compute completeness", T + "test_api_flow.py::test_sky02_*", "Secret detection is pattern-based and can miss unusual names."),
 "R-4.5": ("implemented", "blocked", "offline + scripted stand-in", "api.py modes, ask.py, _after_data_change", T + "test_assisted.py; test_api_flow.py::test_bounded_*", "Assisted mode never ran against a live model (no credentials)."),
 "R-4.6": ("implemented", "pass", "offline", "api.py set_mode, recheck_pending", T + "test_api_flow.py::test_modes_preserve_*", ""),
 "R-4.7": ("implemented", "pass", "offline", "api.py approve, approval_state", T + "test_api_flow.py::test_changed_input_*, test_approval_expiry", ""),
 "R-5.1": ("implemented", "pass", "browser, offline", "charts.tsx Waterfall, Topology", "e2e::test_brush_matches_api_*", "Link is highlight-only: selecting a service dims other lanes."),
 "R-5.2": ("implemented", "pass", "browser + API", "services.brush; engine/telemetry.window_contribution", "e2e::test_brush_matches_api_*; " + T + "test_api_flow.py::test_brush_*", "Spend share is time-proportional."),
 "R-5.3": ("implemented", "pass", "browser, offline", "views.tsx Inspector", "e2e::test_theme_persists_* (inspector content)", "Stacked table with Existing/Proposed columns rather than two panes."),
 "R-5.4": ("implemented", "pass", "browser, offline", "App.tsx PAGES, Landing, workspace select", "e2e::test_fresh_workspace_*", "'Connect' is file import only; no live connectors."),
 "R-5.5": ("partial", "pass", "browser, offline", "ask.py suggestions, answer_offline; views.tsx Ask", "e2e::test_keyboard_brush_ask_*", "Suggestions depend on the run outcome, not on the selected service or brushed window."),
 "R-5.6": ("implemented", "pass", "browser + API", "api.py Caller.view; security.hide_sensitive", "e2e::test_theme_persists_*; " + T + "test_api_flow.py::test_sky02_secrets_*", "Key-name based; free-text notes are not scanned for identifiers."),
 "R-5.7": ("implemented", "pass", "browser", "theme.ts PRESETS; studio.tsx", "e2e::test_six_presets_*; vitest native swatches", ""),
 "R-5.8": ("implemented", "pass", "vitest + browser", "theme.ts derive", "frontend/src/theme.test.ts (24 variants); e2e::test_six_presets_*", "System mode not exercised in a browser test."),
 "R-5.9": ("implemented", "pass", "vitest + browser", "theme.ts derive (density, motion, type_scale, ensure)", "e2e::test_theme_persists_* (compact, motion off); vitest custom accents", "Type-size slider, spacious and 'reduced' motion were not exercised in the browser."),
 "R-5.10": ("partial", "not run", "", "styles.css tokens; exports.to_html", "none dedicated", "Only the HTML export takes a preset (native scheme); Markdown/CSV/JSON are unthemed."),
 "R-5.11": ("implemented", "pass", "API + browser + vitest", "studio.tsx; api.py put_theme; theme.ts validate", T + "test_api_flow.py::test_theme_prefs_*; e2e::test_theme_persists_*", "Undo and the JSON import file chooser were not driven in the browser."),
 "R-5.12": ("implemented", "pass", "browser", "frontend/index.html inline script", "e2e::test_theme_persists_* (bundle blocked)", ""),
 "R-5.13": ("implemented", "pass", "browser", "views.tsx Activity (events), charts .blk transitions", "e2e::test_sky01_ui_* (first viewport), test_step_through_*", "First-viewport check done at 1440x900 only."),
 "R-5.14": ("implemented", "pass", "browser", "theme.ts apply (CSS variables only)", "e2e::test_brush_matches_api_and_survives_theme_switch", "1px scroll drift between presets; switching during a running task not tested."),
 "R-5.15": ("partial", "pass", "browser + vitest", "styles.css :focus-visible; charts DataTable; From/To brush", "e2e::test_keyboard_*, test_responsive_* (>=40px), vitest contrast", "Compact density lowers controls to 34px; no screen-reader test; focus order not audited."),
 "R-5.16": ("implemented", "pass", "browser", "styles.css media query", "e2e::test_responsive_no_overflow_and_screenshots", "Charts are hard to read at 390px (they scale down)."),
 "R-5.17": ("partial", "not run", "browser (some)", "App.tsx banners; views.tsx Empty", "e2e covers empty, stale, denied, partial(API)", "Offline/retry and loading states exist but were not tested."),
 "R-6.1": ("implemented", "pass", "unit + API + browser + export", "engine/budget.py; spec/ACCEPTANCE_CASE.json read by tests only", T + "test_acceptance_independent.py; test_runtime_isolation.py; e2e::test_sky01_ui_*", ""),
 "R-6.2": ("implemented", "pass", "unit + API + browser", "runs.py boundary replays; services.compute", T + "test_api_flow.py::test_sky02_*; e2e::test_fresh_workspace_*", ""),
 "R-6.3": ("implemented", "pass", "browser + API", "api.py reset, run_step, evaluate, export", "e2e::test_step_through_shows_real_events_then_reset", ""),
 "R-6.4": ("implemented", "pass", "unit + API", "", T + "test_acceptance_independent.py; test_api_flow.py::test_adversarial_*, test_missing_dependency_*, test_changed_input_*", ""),
 "R-6.5": ("implemented", "pass", "API", "api.py owned()", T + "test_api_flow.py::test_workspace_isolation_guessing_ids", ""),
 "R-6.6": ("implemented", "pass", "synthetic benchmark", "scripts/benchmark.py; docs/benchmark/", "python scripts/benchmark.py", "Synthetic generator shares its failure mechanism with the model under test; investigation time is machine time."),
 "R-6.7": ("implemented", "pass", "inspection", "docs/pilot_plan.md", "n/a (document)", "Not agreed with any buyer."),
 "R-7.1": ("implemented", "pass", "Linux, SQLite", "backend/, frontend/", "scripts/verify.sh", "PostgreSQL path never executed."),
 "R-7.2": ("implemented", "blocked", "mock transport", "llm.py OpenAICompatible, DEFAULT_BASE", T + "test_assisted.py::test_provider_*", "No call to Hugging Face, Groq or Ollama was made."),
 "R-7.3": ("partial", "pass", "mock transport", "llm.py complete; ask.py ceilings", T + "test_assisted.py::test_provider_timeout_*, test_token_ceiling_*", "An in-flight Ask cannot be cancelled by the user (runs can)."),
 "R-7.4": ("implemented", "pass", "offline", "schemas.py; docs/openapi.json", T + "test_api_flow.py", ""),
 "R-7.5": ("implemented", "pass", "offline", "api.py events; api.ts streamEvents; runs.py RunStep", T + "test_api_flow.py::test_event_stream_*, test_recovery_*", "Client-side reconnect logic has no automated test."),
 "R-7.6": ("implemented", "pass", "offline", "api.py create_run; runs.py execute (one transaction per step)", T + "test_api_flow.py::test_idempotency_*, test_recovery_*", "Crash is simulated by editing the database, not by killing a process."),
 "R-7.7": ("implemented", "pass", "API", "api.py need(), owned()", T + "test_api_flow.py::test_role_matrix, test_workspace_isolation_*", "No cache layer exists. Tokens do not expire and cannot be revoked."),
 "R-7.8": ("implemented", "pass", "API", "ingest.parse_file; security.csv_cell; exports.to_html escape", T + "test_api_flow.py::test_adversarial_uploads_and_inputs", "Retention is documented, not enforced; no rate limiting."),
 "R-7.9": ("implemented", "pass", "inspection", "no external checkout referenced", "n/a", "No OMNI adapter was written (no OMNI runtime available)."),
 "R-8.1": ("implemented", "pass", "inspection", "docs/architecture.md", "n/a", ""),
 "R-8.2": ("implemented", "pass", "Linux", "backend/tests, frontend/src/theme.test.ts, e2e", "scripts/verify.sh", ""),
 "R-8.3": ("implemented", "pass", "vitest + browser", "theme.test.ts; docs/screenshots/", "e2e::test_six_presets_*, test_brush_*", "Screenshots were inspected by the author for 3 of 21 files; the rest by automated overflow/contrast checks only."),
 "R-8.4": ("partial", "pass", "browser", "", "e2e::test_theme_persists_* (motion off), test_keyboard_*", "'reduced' motion and OS prefers-reduced-motion not tested; keyboard coverage is partial."),
 "R-8.5": ("implemented", "pass", "Linux", "scripts/verify.sh (new venv, npm ci, no SKYWARD_* vars)", "docs/verification/clean_install.log", "Windows not run."),
 "R-8.6": ("implemented", "not run", "", "requirements*.txt, package-lock.json, .env.example, Dockerfile, docker-compose.yml, scripts/*.ps1, .github/workflows/ci.yml", "none", "Docker, PowerShell scripts and the CI workflow were never executed."),
 "R-8.7": ("implemented", "pass", "inspection + run", "backend/skyward/synth.py, docs/", "python scripts/generate_synthetic.py; scripts/build_evidence.py", ""),
 "R-8.8": ("implemented", "pass", "inspection", "README.md", "n/a", ""),
 "R-8.9": ("implemented", "pass", "inspection", "STATUS.md", "n/a", ""),
 "R-9.1": ("implemented", "pass", "browser", "views.tsx Reliability", "docs/screenshots/reliability_1440.png", "Waterfall added above the budget blocks; see deviations."),
 "R-9.2": ("implemented", "pass", "browser", "views.tsx ConfigDiff", "docs/screenshots/diff_1440.png", ""),
 "R-9.3": ("implemented", "pass", "browser", "views.tsx Review + Studio", "e2e::test_six_presets_light_and_dark_screenshots_with_review_open", ""),
 "R-9.4": ("implemented", "pass", "browser + tests", "api.py run_json (headline/table from stored result)", T + "test_runtime_isolation.py", ""),
 "R-10.1": ("partial", "blocked", "scripted stand-in", "ask.py answer_assisted, verify; docs/verification/assisted_contrast_runs.json", T + "test_assisted.py::test_sky03_*", "No live model: adaptivity shown is that of a scripted policy. Critical item left unverified."),
 "R-10.2": ("implemented", "pass", "UI + API + export", "", "e2e suite; " + T + "test_api_flow.py", ""),
 "R-10.3": ("implemented", "blocked", "", "COMPLETION_REPORT.md section 5", "n/a", "No provider credentials were supplied."),
 "R-10.4": ("implemented", "pass", "inspection", "COMPLETION_REPORT.md section 4", "n/a", "Windows: nothing was run."),
 "R-10.5": ("implemented", "pass", "inspection", "COMPLETION_REPORT.md (self-audit declared)", "n/a", "No independent reviewer; the optional audit prompt in spec/ has not been run."),
 "R-10.6": ("implemented", "pass", "inspection", "COMPLETION_REPORT.md, docs/REQUIREMENTS_MATRIX.md, docs/verification/", "n/a", ""),
}
reg = json.loads((ROOT / "docs" / "requirements_register.json").read_text())["requirements"]
assert {r[0] for r in reg} == set(S), set(S) ^ {r[0] for r in reg}
rows, counts = [], {}
for rid, sec, prio, text in reg:
    impl, ver, env, ev, test, lim = S[rid]
    for scope in ("all", prio):
        c = counts.setdefault(scope, {"N": 0, "I": 0, "V": 0, "partial": 0, "missing": 0, "failed": 0, "blocked": 0, "not_run": 0})
        c["N"] += 1
        c["I"] += impl == "implemented"
        c["V"] += impl == "implemented" and ver == "pass"
        c["partial"] += impl == "partial"
        c["missing"] += impl == "missing"
        c["failed"] += ver == "fail"
        c["blocked"] += ver == "blocked"
        c["not_run"] += ver == "not run"
    rows.append(f"| {rid} | {sec} | {prio} | {text} | {impl} | {ver} | {env} | {ev} | {test} | {lim} |")
(ROOT / "docs" / "requirements_counts.json").write_text(json.dumps(counts, indent=1))
head = ("# Requirements matrix\n\nRegister frozen in `docs/requirements_register.json` before implementation; statuses merged by "
        "`scripts/build_evidence.py`. Verification environment is Linux, offline, synthetic data unless stated. "
        "`V` counts only rows that are fully implemented AND passed. Self-assessed: no independent reviewer.\n\n"
        f"Counts: `{json.dumps(counts['all'])}`\n\n"
        "| ID | § | Priority | Requirement | Implementation | Verification | Environment | Evidence | Test / command | Limitation, next action |\n|---|---|---|---|---|---|---|---|---|---|\n")
(ROOT / "docs" / "REQUIREMENTS_MATRIX.md").write_text(head + "\n".join(rows) + "\n")
print(json.dumps(counts, indent=1))
