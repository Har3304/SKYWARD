"""Benchmark: budget replay (SKYWARD) vs utilization-only sizing on identical synthetic held-out examples.

SYNTHETIC ONLY. Ground truth = per-minute simulation the methods never see; both methods get the same hourly export.
  python scripts/benchmark.py --seed 20261221 --n 300
"""
import argparse
import json
import os
import random
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ["SKYWARD_DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/bench.db"

from skyward import cli, db as dbm, ingest, services as S, synth  # noqa: E402
from skyward.engine import budget, telemetry  # noqa: E402
from skyward.models import User, Workspace  # noqa: E402

a = argparse.ArgumentParser()
a.add_argument("--seed", type=int, default=20261221)
a.add_argument("--n", type=int, default=300)
a.add_argument("--n-hyp", type=int, default=90)
args = a.parse_args()
TARGET, UTIL_LIMIT = "99.9", 80.0
rng = random.Random(args.seed)
raw, pairs = [], []
for i in range(args.n):
    ex = synth.example(rng)
    rows = hourly = synth.hourly(ex)
    bk = [{"ts": str(h), "requests": r["requests"], "failures": r["failures"], "peak_rpm": r["peak_rpm"]} for h, r in enumerate(rows)]
    total = sum(r["requests"] for r in rows)
    allowed = budget.allowed_failures(total, TARGET)
    base_cost = Decimal(ex["replicas"] * 2 * 24 + 48)
    for r in range(1, ex["replicas"]):
        truth_fail = synth.true_failures(ex, r)
        unsafe = truth_fail > allowed
        cap_h = ex["cap_min"] * 60
        modeled = telemetry.replay(bk, r, f"{cap_h:.4f}")["failures"]
        hourly_only_accept = modeled <= allowed
        b_accept = hourly_only_accept and not telemetry.peak_exceedances(bk, r, f"{cap_h:.4f}")
        p95 = telemetry.percentile([x["requests"] / (cap_h * r) * 100 for x in hourly], 95)
        u_accept = p95 <= UTIL_LIMIT
        cost = Decimal(r * 2 * 24 + 48)
        pairs.append({"example": i, "cause": ex["cause"], "replicas": r, "baseline_replicas": ex["replicas"], "allowed": allowed,
                      "true_failures": truth_fail, "truly_unsafe": unsafe, "modeled_failures_hourly": modeled,
                      "budget_replay_accepts": b_accept, "utilization_only_accepts": u_accept, "hourly_only_accepts": hourly_only_accept,
                      "p95_hourly_utilization_pct": round(p95, 3), "savings_pct": float((base_cost - cost) * 100 / base_cost)})


def score(key):
    unsafe = [p for p in pairs if p["truly_unsafe"]]
    safe = [p for p in pairs if not p["truly_unsafe"]]
    rej = sum(1 for p in unsafe if not p[key])
    picks, bad_picks = [], 0
    for i in range(args.n):
        acc = [p for p in pairs if p["example"] == i and p[key]]
        if acc:
            best = min(acc, key=lambda p: p["replicas"])
            if best["truly_unsafe"]:
                bad_picks += 1
            else:
                picks.append(best["savings_pct"])
    return {"unsafe_rejected": {"numerator": rej, "denominator": len(unsafe), "unit": "candidate proposals",
                                "rate": rej / len(unsafe) if unsafe else None},
            "safe_accepted": {"numerator": sum(1 for p in safe if p[key]), "denominator": len(safe), "unit": "candidate proposals"},
            "cheapest_accepted_option_truly_unsafe": {"numerator": bad_picks, "denominator": args.n, "unit": "examples"},
            "modeled_savings_among_feasible_picks": {"mean_pct": statistics.mean(picks) if picks else None, "n": len(picks),
                                                     "unit": "% of modeled baseline cost"}}


# ---- hypothesis accuracy + investigation time, through the real ingestion + investigator code
cli.init_db()
hyp, times = [], []
hr = random.Random(args.seed + 1)
MAP = {"H-capacity": "capacity", "H-deploy": "deploy", "H-dependency": "dependency", None: None}
with dbm.session_scope() as db:
    for i in range(args.n_hyp):
        ex = synth.example(hr)
        ws = Workspace(name=f"b{i}", kind="fresh", policy={})
        db.add(ws)
        db.flush()
        u = User(workspace_id=ws.id, name="b", role="owner", token_hash=f"bench-{args.seed}-{i}-{time.time_ns()}")
        db.add(u)
        db.flush()
        files = synth.to_csv(ex)
        w = files.pop("window")
        for kind in ("prices", "dependencies", "resource_limits", "deploy_markers", "telemetry"):
            ingest.commit(db, ingest.preview(db, ws.id, u.id, kind, kind + ".csv", files[kind].encode()))
        inputs = {"source": "telemetry", "service": "svc", "target_pct": TARGET, "window_start": w[0], "window_end": w[1],
                  "baseline_config": "current", "candidate_replicas": max(1, ex["replicas"] - 1)}
        t0 = time.perf_counter()
        out = S.rank_hypotheses(db, ws.id, inputs)
        times.append((time.perf_counter() - t0) * 1000)
        hyp.append({"example": i, "true_cause": ex["cause"], "investigator_top": MAP[out.get("top")], "utilization_only_top": "capacity"})
        db.rollback()
ok = sum(1 for h in hyp if h["investigator_top"] == h["true_cause"])
ok_u = sum(1 for h in hyp if h["utilization_only_top"] == h["true_cause"])
result = {
    "label": "SYNTHETIC benchmark. No live calls, no replayed responses, no customer data. Not evidence of field performance.",
    "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "configuration": {"seed": args.seed, "examples": args.n, "candidate_proposals": len(pairs), "target_pct": TARGET,
                      "utilization_only_rule": f"accept if p95 hourly utilization <= {UTIL_LIMIT}%",
                      "budget_replay_rule": "accept if hourly capacity replay failures <= allowance AND no recorded peak-minute rate exceeds capacity (shipped engine)",
                      "truth": "per-minute overflow simulation + background failures; hidden from both methods",
                      "hypothesis_examples": args.n_hyp, "hypothesis_seed": args.seed + 1},
    "budget_replay (shipped: hourly replay + peak-minute guard)": score("budget_replay_accepts"),
    "utilization_only (baseline)": score("utilization_only_accepts"),
    "hourly_replay_only (first version, superseded: see results_before_peak_guard.json)": score("hourly_only_accepts"),
    "hypothesis_accuracy": {"investigator": {"numerator": ok, "denominator": len(hyp)},
                            "utilization_only_always_capacity": {"numerator": ok_u, "denominator": len(hyp)}, "unit": "top-1 matches"},
    "investigation_time": {"what": "wall-clock of the investigator function (machine time, NOT analyst time)", "unit": "ms",
                           "median": round(statistics.median(times), 3), "max": round(max(times), 3), "n": len(times),
                           "utilization_only": "not measured (no investigation step exists in that method)"},
}
out = ROOT / "docs" / "benchmark"
out.mkdir(parents=True, exist_ok=True)
(out / "results.json").write_text(json.dumps(result, indent=2))
(out / "raw_pairs.json").write_text(json.dumps(pairs))
(out / "raw_hypotheses.json").write_text(json.dumps(hyp))
print(json.dumps(result, indent=2))
