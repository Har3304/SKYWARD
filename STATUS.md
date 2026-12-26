# STATUS

Updated 2026-12-22. Readiness: **demo-ready for the offline demo**. Not a pilot candidate.

## Done
- Budget engine with independent acceptance tests; ingestion with preview, corrections, duplicates, revert, reprocess
- Runs with checkpoints, events, step-through, cancel, resume; five roles with tool allowlists and traces
- Ask (offline rules; model loop with verifier, tested only with a scripted stand-in)
- Approvals bound to input hash with expiry; three modes; tenant and role checks
- UI: seven pages, brush, inspector, what-if, review, exports, presenter view, six presets × light/dark, studio
- 70 backend tests, 40 token tests, 11 browser tests passing on Linux; synthetic benchmark; docs and reports

## Open risks
1. Assisted mode has never met a live model (critical requirement R-10.1 unverified).
2. Token auth without expiry or revocation.
3. Windows, Docker, CI and PostgreSQL paths never executed.
4. Capacity model is simple and only as good as the export (needs `peak_rpm` for the burst check).
5. `mypy` reports 43 errors.

## Resume
```bash
./scripts/verify.sh          # everything should match docs/verification/summary.tsv
```
Continuation prompt: "In SKYWARD, set SKYWARD_LLM_PROVIDER, SKYWARD_LLM_MODEL and SKYWARD_LLM_API_KEY in an untracked .env, switch a demo workspace to assisted mode, ask 'What would make the candidate pass the target?' before and after changing candidate failures from 15 to 10, save both traces and usage to docs/verification/assisted_live_runs.json, and update R-4.5, R-7.2, R-10.1 and R-10.3 in scripts/build_evidence.py from what actually happened."
