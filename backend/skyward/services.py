"""Domain services shared by the API, the run worker, the Ask panel and the demo seeder."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from decimal import Decimal

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.orm import Session

from .engine import budget, telemetry
from .engine.budget import D, _s
from .models import Fact
from .schemas import ScenarioInputs
from .security import canonical_hash, redact_secrets

_inputs = TypeAdapter(ScenarioInputs)


class DomainError(ValueError):
    """User-correctable problem (missing dependency, bad window ...). Message is safe to show."""


def iso(dt: datetime | None) -> str | None:
    return None if dt is None else dt.replace(tzinfo=None).isoformat(timespec="seconds") + "Z"


def utc_naive(dt: datetime) -> datetime:
    return dt if dt.tzinfo is None else dt.astimezone(timezone.utc).replace(tzinfo=None)


def parse_inputs(obj: dict):
    return _inputs.validate_python(obj)


def dump_inputs(model) -> dict:
    return redact_secrets(model.model_dump(mode="json"))


def facts(db: Session, ws: str, kind: str, service: str | None = None) -> list[Fact]:
    q = select(Fact).where(Fact.workspace_id == ws, Fact.kind == kind)
    if service is not None:
        q = q.where(Fact.service == service)
    return list(db.scalars(q.order_by(Fact.ts, Fact.natural_key)))


def _window_facts(db, ws, inp) -> list[Fact]:
    a, b = utc_naive(inp.window_start), utc_naive(inp.window_end)
    return [f for f in facts(db, ws, "telemetry", inp.service) if a <= f.ts < b]


def _limit(db, ws, inp) -> Fact:
    for f in facts(db, ws, "resource_limits", inp.service):
        if f.data["config"] == inp.baseline_config:
            return f
    raise DomainError(f"missing dependency: no resource limits named '{inp.baseline_config}' for service '{inp.service}'")


def _prices(db, ws, at: datetime) -> tuple[dict[str, Decimal], list[str]]:
    out, ids = {}, []
    for f in facts(db, ws, "prices"):
        if f.valid_from <= at and (f.valid_to is None or at < f.valid_to):
            out[f.data["sku"]] = D(f.data["price_usd"])
            ids.append(f.id)
    return out, ids


def input_hash(db: Session, ws: str, inputs: dict) -> str:
    """Hash of the scenario inputs plus every fact the calculation reads. Any data change => new hash."""
    inp = parse_inputs(inputs)
    dep: list = []
    if inp.source == "telemetry":
        dep += [(f.id, f.transform_version, f.data) for f in _window_facts(db, ws, inp)]
        dep += [(f.id, f.data) for f in facts(db, ws, "resource_limits", inp.service)]
        dep += [(f.id, f.data, iso(f.valid_from), iso(f.valid_to)) for f in facts(db, ws, "prices")]
    return canonical_hash({"inputs": dump_inputs(inp), "facts": dep})


def compute(db: Session, ws: str, inputs: dict, override_candidate_failures: int | None = None) -> dict:
    """Single calculation path for demo, real imports, what-if, runs and exports."""
    inp = parse_inputs(inputs)
    out: dict = {"source": inp.source, "modeled": False, "notes": []}
    if inp.source == "direct":
        cf = inp.candidate.failures if override_candidate_failures is None else override_candidate_failures
        res = budget.evaluate(inp.requests, inp.target_pct, inp.baseline.cost, inp.baseline.failures,
                              inp.candidate.cost, cf, inp.telemetry_complete)
        out.update(budget=res.as_dict(), completeness={"complete": inp.telemetry_complete, "missing_buckets": [],
                                                        "expected_buckets": None},
                   config={"baseline": redact_secrets(inp.baseline.config), "candidate": redact_secrets(inp.candidate.config)},
                   cost={"baseline": {"items": [], "total_usd": res.baseline.cost},
                         "candidate": {"items": [], "total_usd": res.candidate.cost}},
                   buckets=None, percentiles=None, fact_refs=[])
        out["notes"].append("Failure counts were entered directly (recorded outcome), not modeled.")
        return out
    a, b = utc_naive(inp.window_start), utc_naive(inp.window_end)
    tf = _window_facts(db, ws, inp)
    comp = telemetry.completeness([f.ts for f in tf], a, b, inp.bucket_s)
    lim = _limit(db, ws, inp)
    prices, price_ids = _prices(db, ws, a)
    hours = Decimal(int((b - a).total_seconds())) / Decimal(3600)
    base_rep, cap = int(lim.data["replicas"]), lim.data["capacity_per_replica"]
    try:
        cost_b = telemetry.itemised_cost(base_rep, hours, prices)
        cost_c = telemetry.itemised_cost(inp.candidate_replicas, hours, prices)
    except KeyError as e:
        raise DomainError(f"missing dependency: {e.args[0]} valid at {a.date()} (import a dated price table)")
    bk = [{"ts": iso(f.ts), "requests": f.data["requests"], "failures": f.data["failures"],
           "peak_rpm": f.data.get("peak_rpm")} for f in tf]
    if not bk:
        raise DomainError("no telemetry for this service in the selected window")
    asm = inp.assumptions
    spiked = D(asm.spike_multiplier) != 1
    if spiked:
        rb = telemetry.replay(bk, base_rep, cap, asm.spike_multiplier, asm.spike_from, asm.spike_to)
    else:  # no assumption applied -> baseline is exactly what was observed
        rows = [{"ts": x["ts"], "demand": x["requests"], "carried": x["failures"], "overflow": 0,
                 "failures": x["failures"], "capacity": _s(D(cap) * base_rep),
                 "utilization_pct": float(Decimal(x["requests"]) * 100 / (D(cap) * base_rep))} for x in bk]
        rb = {"requests": sum(x["requests"] for x in bk), "failures": sum(x["failures"] for x in bk), "buckets": rows}
    rc = telemetry.replay(bk, inp.candidate_replicas, cap, asm.spike_multiplier, asm.spike_from, asm.spike_to)
    cf = rc["failures"] if override_candidate_failures is None else override_candidate_failures
    res = budget.evaluate(rb["requests"], inp.target_pct, cost_b["total_usd"], rb["failures"],
                          cost_c["total_usd"], cf, comp["complete"])
    bd = res.as_dict()
    peaks = telemetry.peak_exceedances(bk, inp.candidate_replicas, cap, inp.bucket_s, asm.spike_multiplier)
    bd["burst_risk"] = bool(peaks)
    if peaks and bd["decision"] == "accept" and override_candidate_failures is None:
        bd["decision"], bd["reasons"] = "reject", ["peak_minute_rate_exceeds_candidate_capacity"]
    cpu = [f.data.get("cpu_pct") for f in tf]
    util_c = [r["utilization_pct"] for r in rc["buckets"]]
    util_b = [r["utilization_pct"] for r in rb["buckets"]]
    out.update(
        modeled=True, budget=bd, completeness=comp,
        peaks={"exceedances": peaks, "buckets_with_peak": sum(1 for x in bk if x["peak_rpm"] is not None), "buckets": len(bk)},
        config={"baseline": {"name": lim.data["config"], "replicas": base_rep, "capacity_per_replica": cap,
                             "capacity_unit": "requests/hour", "cpu_cores": lim.data.get("cpu_cores"),
                             "mem_gb": lim.data.get("mem_gb"), **(lim.data.get("settings") or {})},
                "candidate": {"name": f"{lim.data['config']}-candidate", "replicas": inp.candidate_replicas,
                              "capacity_per_replica": cap, "capacity_unit": "requests/hour",
                              "cpu_cores": lim.data.get("cpu_cores"), "mem_gb": lim.data.get("mem_gb"),
                              **(lim.data.get("settings") or {})}},
        cost={"baseline": cost_b, "candidate": cost_c},
        buckets={"baseline": rb["buckets"], "candidate": rc["buckets"], "baseline_modeled": spiked},
        percentiles={"cpu_pct_observed": {p: telemetry.percentile(cpu, q) for p, q in (("p50", 50), ("p95", 95), ("p99", 99))},
                     "utilization_baseline": {p: telemetry.percentile(util_b, q) for p, q in (("p50", 50), ("p95", 95), ("max", 100))},
                     "utilization_candidate": {p: telemetry.percentile(util_c, q) for p, q in (("p50", 50), ("p95", 95), ("max", 100))}},
        fact_refs=[f.id for f in tf] + [lim.id] + price_ids)
    out["notes"].append("Candidate failures are MODELED: recorded demand replayed against candidate capacity "
                        "(requests above capacity are assumed to fail; recorded failures carry over).")
    out["notes"].append("Cost is MODELED from the dated price table; it is not a bill.")
    if spiked:
        out["notes"].append(f"Assumption applied: demand x{_s(D(asm.spike_multiplier))} in the selected window.")
    if out["peaks"]["exceedances"]:
        out["notes"].append(f"Burst check: the recorded peak-minute rate exceeds candidate capacity in "
                            f"{len(out['peaks']['exceedances'])} bucket(s).")
    if out["peaks"]["buckets_with_peak"] < out["peaks"]["buckets"]:
        out["notes"].append(f"Burst check covers {out['peaks']['buckets_with_peak']} of {out['peaks']['buckets']} buckets "
                            "(peak_rpm missing for the rest); bursts inside those hours are not modeled.")
    return out


def brush(db, ws, inputs: dict, lo: int, hi: int) -> dict:
    r = compute(db, ws, inputs)
    if not r["buckets"]:
        raise DomainError("this scenario has no time buckets to brush (direct input)")
    al = r["budget"]["allowed"]
    try:
        return {"lo": lo, "hi": hi, "from": r["buckets"]["baseline"][lo]["ts"], "to": r["buckets"]["baseline"][hi]["ts"],
                "allowed": al,
                "baseline": telemetry.window_contribution(r["buckets"]["baseline"], lo, hi, al, r["cost"]["baseline"]["total_usd"]),
                "candidate": telemetry.window_contribution(r["buckets"]["candidate"], lo, hi, al, r["cost"]["candidate"]["total_usd"]),
                "modeled": True}
    except (ValueError, IndexError):
        raise DomainError("brush window is outside the recorded buckets")


def min_passing_replicas(db, ws, inputs: dict) -> dict | None:
    """Smallest replica count below baseline that still meets the target (telemetry scenarios)."""
    inp = parse_inputs(inputs)
    if inp.source != "telemetry":
        return None
    base = int(_limit(db, ws, inp).data["replicas"])
    tried, best = [], None
    for n in range(1, base + 1):
        r = compute(db, ws, {**inputs, "candidate_replicas": n})["budget"]
        tried.append({"replicas": n, "failures": r["candidate"]["failures"], "cost": r["candidate"]["cost"],
                      "decision": r["decision"]})
        if best is None and r["candidate"]["meets_target"] and not r.get("burst_risk"):
            best = n
    return {"baseline_replicas": base, "min_passing_replicas": best, "tried": tried}


def rollback_plan(r: dict) -> list[dict]:
    b = r["budget"]
    allowed, req = b["allowed"], b["requests"]
    plan = [{"id": "RB-1", "trigger": "failed_requests_gt", "threshold": allowed, "unit": "failed requests",
             "text": f"Roll back if failed requests exceed {allowed} within any {req:,} consecutive requests "
                     f"(the full error budget at {b['target_pct']}%)."},
            {"id": "RB-2", "trigger": "burn_rate_gt", "threshold": 2, "unit": "x budget rate",
             "text": f"Roll back if the failure rate over one bucket is more than 2x the budgeted rate "
                     f"({_s(Decimal(100) - D(b['target_pct']))}% of requests)."}]
    if r.get("percentiles"):
        mx = r["percentiles"]["utilization_candidate"]["max"]
        plan.append({"id": "RB-3", "trigger": "utilization_gt", "threshold": 100, "unit": "% of capacity",
                     "text": f"Roll back if demand exceeds candidate capacity in any bucket (modeled peak "
                             f"{mx:.1f}% of capacity)."})
    plan.append({"id": "RB-4", "trigger": "restore", "threshold": None, "unit": None,
                 "text": "Rollback action: restore the baseline configuration shown in the diff. "
                         "SKYWARD never applies or reverts changes itself."})
    return plan


def config_diff(r: dict) -> list[dict]:
    a, c = r["config"]["baseline"], r["config"]["candidate"]
    rows = [{"field": k, "baseline": a.get(k), "candidate": c.get(k), "changed": a.get(k) != c.get(k)}
            for k in sorted(set(a) | set(c))]
    b = r["budget"]
    rows += [{"field": "cost_usd", "baseline": b["baseline"]["cost"], "candidate": b["candidate"]["cost"], "changed": True, "derived": True},
             {"field": "failures", "baseline": b["baseline"]["failures"], "candidate": b["candidate"]["failures"], "changed": True, "derived": True}]
    return rows


# ---------------------------------------------------------------- topology / waterfall
def topology(db, ws) -> dict:
    deps = facts(db, ws, "dependencies")
    tel = facts(db, ws, "telemetry")
    stats: dict[str, dict] = {}
    for f in tel:
        s = stats.setdefault(f.service, {"requests": 0, "failures": 0, "buckets": 0})
        s["requests"] += f.data["requests"]
        s["failures"] += f.data["failures"]
        s["buckets"] += 1
    names = sorted(set(stats) | {d.service for d in deps} | {d.data["target"] for d in deps})
    return {"nodes": [{"id": n, **stats.get(n, {"requests": 0, "failures": 0, "buckets": 0}),
                       "has_telemetry": n in stats} for n in names],
            "edges": [{"source": d.service, "target": d.data["target"]} for d in deps]}


def waterfall(db, ws) -> dict:
    tel = facts(db, ws, "telemetry")
    lanes: dict[str, list] = {}
    for f in tel:
        lanes.setdefault(f.service, []).append({"ts": iso(f.ts), "requests": f.data["requests"],
                                                "failures": f.data["failures"], "fact_id": f.id})
    marks = [{"service": m.service, "ts": iso(m.ts), "version": m.data["version"], "note": m.data.get("note", "")}
             for m in facts(db, ws, "deploy_markers")]
    ts = sorted({f.ts for f in tel})
    return {"lanes": [{"service": s, "buckets": b} for s, b in sorted(lanes.items())], "markers": marks,
            "from": iso(ts[0]) if ts else None, "to": iso(ts[-1]) if ts else None}


# ---------------------------------------------------------------- monitor / investigator (deterministic)
def detect_drift(db, ws, inputs: dict) -> dict:
    inp = parse_inputs(inputs)
    if inp.source != "telemetry":
        return {"status": "skipped", "reason": "direct input has no telemetry to monitor", "findings": []}
    tf = _window_facts(db, ws, inp)
    a, b = utc_naive(inp.window_start), utc_naive(inp.window_end)
    marks = [m for m in facts(db, ws, "deploy_markers", inp.service) if a < m.ts < b]
    findings = []
    for m in marks:
        pre = [f for f in tf if f.ts < m.ts]
        post = [f for f in tf if f.ts >= m.ts]
        if not pre or not post:
            continue

        def rate(fs):
            q = sum(f.data["requests"] for f in fs)
            return (sum(f.data["failures"] for f in fs) * 100 / q) if q else 0.0

        def cpu(fs):
            v = [f.data["cpu_pct"] for f in fs if f.data.get("cpu_pct") is not None]
            return telemetry.percentile(v, 95)
        d_rate, c0, c1 = rate(post) - rate(pre), cpu(pre), cpu(post)
        findings.append({"marker": m.data["version"], "ts": iso(m.ts), "failure_rate_pct_before": rate(pre),
                         "failure_rate_pct_after": rate(post), "cpu_p95_before": c0, "cpu_p95_after": c1,
                         "drift": abs(d_rate) > 0.05 or (c0 is not None and c1 is not None and abs(c1 - c0) > 15),
                         "evidence_refs": [f.id for f in pre[-1:] + post[:1]]})
    return {"status": "completed", "findings": findings, "drift_detected": any(f["drift"] for f in findings)}


def rank_hypotheses(db, ws, inputs: dict) -> dict:
    """Rank causes of the failures in the window with evidence and counterevidence. Deterministic scoring."""
    inp = parse_inputs(inputs)
    if inp.source != "telemetry":
        return {"status": "skipped", "reason": "direct input has no telemetry to investigate", "hypotheses": []}
    tf = _window_facts(db, ws, inp)
    lim = _limit(db, ws, inp)
    cap = D(lim.data["capacity_per_replica"]) * int(lim.data["replicas"])
    total_f = sum(f.data["failures"] for f in tf)
    if total_f == 0:
        return {"status": "completed", "hypotheses": [], "note": "no failures recorded in the window"}
    a, b = utc_naive(inp.window_start), utc_naive(inp.window_end)
    # H1 capacity: share of failures in buckets at >= 90% of baseline capacity (by peak-minute rate when recorded)
    def util(f):
        peak = f.data.get("peak_rpm")
        hourly = Decimal(peak * 60) if peak else Decimal(f.data["requests"])
        return float(hourly * 100 / cap)
    hot = [f for f in tf if util(f) >= 90]
    s_cap = sum(f.data["failures"] for f in hot) / total_f
    # H2 deploy: share of failures after the latest marker, relative to share of requests after it
    marks = [m for m in facts(db, ws, "deploy_markers", inp.service) if a < m.ts < b]
    s_dep, dep_txt, dep_ref = 0.0, "no deployment marker inside the window", []
    if marks:
        m = marks[-1]
        post, pre = [f for f in tf if f.ts >= m.ts], [f for f in tf if f.ts < m.ts]
        rq, pq = sum(f.data["requests"] for f in post), sum(f.data["requests"] for f in pre)
        r1 = sum(f.data["failures"] for f in post) / rq if rq else 0
        r0 = sum(f.data["failures"] for f in pre) / pq if pq else 0
        s_dep = max(0.0, (r1 - r0) / (r1 + r0)) if (r1 + r0) else 0.0
        dep_txt = f"failure rate {r0 * 100:.3f}% before vs {r1 * 100:.3f}% after {m.data['version']}"
        dep_ref = [f.id for f in post[:1]]
    # H3 dependency: share of this service's failures in buckets where a downstream service also failed
    downs = [d.data["target"] for d in facts(db, ws, "dependencies", inp.service)]
    bad_ts = {f.ts for d in downs for f in facts(db, ws, "telemetry", d) if f.data["failures"] > 0}
    co = [f for f in tf if f.ts in bad_ts and f.data["failures"] > 0]
    s_down = sum(f.data["failures"] for f in co) / total_f if downs else 0.0
    hyps = [
        {"id": "H-capacity", "title": "Demand reached baseline capacity", "score": round(s_cap, 4),
         "evidence": f"{sum(f.data['failures'] for f in hot)} of {total_f} failures fall in buckets at >= 90% of capacity",
         "counterevidence": f"{total_f - sum(f.data['failures'] for f in hot)} failures occurred below 90% of capacity",
         "evidence_refs": [f.id for f in hot[:3]]},
        {"id": "H-deploy", "title": "Regression introduced by a deployment", "score": round(s_dep, 4),
         "evidence": dep_txt, "counterevidence": "failures also present before the marker" if marks and s_dep < 1 else
         ("none recorded" if marks else "no marker to test against"), "evidence_refs": dep_ref},
        {"id": "H-dependency", "title": "Downstream dependency failing", "score": round(s_down, 4),
         "evidence": f"{sum(f.data['failures'] for f in co)} of {total_f} failures coincide with failures in "
                     f"{', '.join(downs) or 'no downstream service'}",
         "counterevidence": "no downstream service recorded" if not downs else
         f"{total_f - sum(f.data['failures'] for f in co)} failures occurred while downstream was healthy",
         "evidence_refs": [f.id for f in co[:3]]},
    ]
    hyps.sort(key=lambda h: (-h["score"], h["id"]))
    return {"status": "completed", "hypotheses": hyps, "top": hyps[0]["id"] if hyps[0]["score"] > 0 else None}


class Timer:
    def __enter__(self):
        self.t = time.perf_counter()
        return self

    def __exit__(self, *a):
        self.ms = (time.perf_counter() - self.t) * 1000
