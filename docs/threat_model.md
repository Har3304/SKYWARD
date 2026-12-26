# Threat model

Scope: single process, single database, local or private-network use. This is a prototype assessment, not a security certification.

| Threat | Control | Tested | Remaining gap |
|---|---|---|---|
| Reading another workspace by guessing ids | Every query filtered by the caller's workspace; foreign and unknown ids both return 404; ids are 96-bit random | `test_workspace_isolation_guessing_ids` | None known |
| Role escalation | Capability table checked on every route | `test_role_matrix` | Any owner can mint another owner |
| Stolen token | Tokens stored as SHA-256; shown once | no | **No expiry, no revocation, no rate limit, kept in browser localStorage** |
| Malicious upload | 2 MB and 50,000-row limits, UTF-8 only, NUL refused, cell length capped, JSON must be a list of objects | `test_adversarial_uploads_and_inputs` | No per-user quota; CSV parsing is in-process |
| Spreadsheet formula injection | Cells starting with `= + - @` are prefixed with `'` | same test | |
| Script injection through names or notes | React escapes text; HTML export uses `html.escape` | same test | No Content-Security-Policy header |
| Secrets in imports or questions | Key- and pattern-based masking before storage, tracing, model prompts and responses | `test_sky02_secrets_*`, `test_token_ceiling_*` | Pattern-based; unusual names pass through |
| Identifiers leaking in a presentation | Server-side hiding for viewer and presenter roles and the presenter switch | same tests | Key-name based; free text is not scanned |
| Prompt injection through imported data | Model sees tool results labelled as data; it can only call read-only tools allowed for its role; unknown arguments refused; a verifier flags unsupported numbers and "apply now" style output; a model answer can never create an approval | `test_assisted.py` (scripted stand-in only) | **Not tested with a live model** |
| Runaway model spend | Step, token and cost ceilings; bounded retries; cooldown; unknown price reported as unknown | mock transport | Cost ceiling only works when prices are configured |
| Approving on stale data | Approval bound to the input hash, with expiry | `test_changed_input_*`, `test_approval_expiry` | |
| Cloud mutation | No cloud SDK, no write client, no credentials field | `test_simulated_only_*` | |
| Theme import as an injection path | Strict schema on client and server; only whitelisted keys; inline script validates cached CSS characters | vitest, `test_theme_prefs_*` | |
| Public demo abuse | Each visit creates an isolated workspace | isolation test | Unlimited workspace creation; no cleanup job |

Transport security, backups and deployment hardening are outside what was built.
