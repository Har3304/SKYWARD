# SKYWARD

**The decision:** a cheaper configuration is on the table. Does it still meet the service target, and what goes into the change review?

SKYWARD replays recorded demand against the proposed configuration, counts the failures against the error budget, rejects savings that break the target, and produces a change review with rollback criteria. It reads exports and simulates. It never changes a cloud resource.

![Service reliability screen, demo workspace](docs/screenshots/reliability_1440.png)

## One-command demo

```bash
./scripts/demo.sh            # Linux / macOS: first run installs, then serves http://127.0.0.1:8000
.\scripts\demo.ps1           # Windows 11 PowerShell (written, not executed in the build environment)
```

Open the address, choose **Open the demo workspace**. Needs Python 3.11+ and Node 20+. No API key, account or paid service.

In the demo: 10,000 recorded requests, a 99.9% target, 4 replicas at $100 against 3 replicas at $80. The candidate saves 20% and is rejected: 15 modeled failures against an allowance of 10. Drag across the 12:00 spike, change the replica count, ask what would make it pass, download the review.

## Measured outcome (synthetic benchmark, not field data)

`python scripts/benchmark.py` : seed 20261221, 300 synthetic service-days, 2,509 candidate proposals, ground truth from a per-minute simulation neither method sees.

| | Unsafe proposals rejected | Safe proposals accepted | Cheapest accepted option was actually unsafe | Mean modeled saving of safe picks |
|---|---|---|---|---|
| SKYWARD replay (shipped) | 1,911 / 1,911 | 440 / 598 | 0 / 300 examples | 20.2% (n=192) |
| Utilization-only sizing (p95 ≤ 80%) | 1,866 / 1,911 | 348 / 598 | 28 / 300 examples | 16.1% (n=188) |
| First SKYWARD version (hourly replay only) | 1,753 / 1,911 | 598 / 598 | 122 / 300 examples | 23.6% (n=143) |

Read this with care. The first version was **worse** than the baseline at rejecting unsafe proposals, because hourly totals hide bursts. A peak-minute guard was added and the shipped engine now rejects every unsafe proposal in this benchmark, but the generator's failure mechanism is the same one the guard checks, so the result is favourable by construction. Top-1 cause ranking: 76 / 90 against 27 / 90 for "always capacity". Raw rows are in `docs/benchmark/`.

## Limitations

- Assisted (model) mode has never run against a live model. Only a scripted stand-in and a mocked HTTP transport were used. Without a provider, Ask uses the offline rules and says so.
- Linux only was tested. Windows scripts, Docker Compose, the CI workflow and PostgreSQL were written and not executed.
- Access is by bearer token per member. There are no passwords, SSO, token expiry or revocation. Do not expose it to the internet.
- The capacity model is simple: requests above capacity fail, recorded failures carry over. Latency is not modeled.
- `mypy` reports 43 errors (optional-value checks). `ruff`, `tsc`, unit, API and browser tests pass.
- Self-audited. See `COMPLETION_REPORT.md` for exact counts and `docs/REQUIREMENTS_MATRIX.md` for every requirement.

## Commands

```bash
./scripts/setup.sh                      # venv + npm ci + build
./scripts/demo.sh [port]                # serve
./scripts/verify.sh                     # clean venv, lint, types, all tests, browser tests, benchmark -> docs/verification/
cd backend && python -m pytest -q       # backend tests
cd frontend && npm test                 # token contrast tests
python -m pytest e2e -q                 # browser tests (needs Chrome: python -m playwright install chrome)
python scripts/generate_synthetic.py --seed 7 --out fixtures/seed7
```

Reset the demo: Settings → Reset workspace. Export: Change review → Download. API description: `docs/openapi.json`, live at `/docs`.

## Layout

`backend/skyward/` engine, ingestion, runs, tools, Ask, API · `frontend/src/` React UI and theme tokens · `e2e/` browser tests · `docs/` architecture, competition, threat model, benchmark, screenshots, verification logs · `spec/` the original brief, reference images and acceptance case (read by tests only).

## Push to GitHub

1. On github.com create a new repository: empty (no README, no licence) and private.
2. In this folder run `push_to_github.bat https://github.com/<you>/<repository>.git` (Windows) or `./push_to_github.sh https://github.com/<you>/<repository>.git` (Linux).
3. When GitHub asks for a password, give a personal access token, not your account password.
