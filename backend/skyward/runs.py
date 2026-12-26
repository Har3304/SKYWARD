"""Durable run execution: checkpointed steps, sequenced events, pause/step, cancel, resume."""
from __future__ import annotations

import threading
import time

from sqlalchemy import func, select

from . import db as dbm
from . import services as S
from . import tools as T
from .config import settings
from .models import Evidence, Proposal, Run, RunEvent, RunStep, now

STEPS = [("intake", "monitor"), ("monitor", "monitor"), ("investigate", "investigator"),
         ("propose", "cost_agent"), ("replay", "replay_worker"), ("review", "reviewer")]
_active: set[str] = set()
_lock = threading.Lock()


def emit(db, run: Run, type_: str, payload: dict | None = None) -> None:
    seq = (db.scalar(select(func.max(RunEvent.seq)).where(RunEvent.run_id == run.id)) or 0) + 1
    db.add(RunEvent(workspace_id=run.workspace_id, run_id=run.id, seq=seq, type=type_, payload=payload or {}))
    db.flush()


def _step(name: str, c: T.Ctx, role: str, acc: dict) -> dict:
    if name == "intake":
        comp = T.call(c, role, "telemetry_completeness", decision="check that every expected bucket is present")
        return {"completeness": comp, "summary": "telemetry complete" if comp["complete"] else
                f"telemetry incomplete: {len(comp['missing_buckets'])} bucket(s) missing"}
    if name == "monitor":
        d = T.call(c, role, "detect_drift", decision="compare telemetry around deployment markers")
        return {"drift": d, "summary": d.get("reason") or f"{len(d['findings'])} marker(s) checked, drift "
                + ("detected" if d.get("drift_detected") else "not detected")}
    if name == "investigate":
        h = T.call(c, role, "rank_hypotheses", decision="rank causes of recorded failures")
        return {"hypotheses": h, "summary": h.get("reason") or (f"top hypothesis: {h['top']}" if h.get("top") else "no failures to explain")}
    if name == "propose":
        o = T.call(c, role, "propose_configs", decision="enumerate smaller configurations with modeled cost")
        return {"options": o, "summary": f"{len(o['options'])} option(s) costed"}
    if name == "replay":
        b = T.call(c, role, "budget_summary", decision="replay recorded demand against the candidate")["budget"]
        th = T.call(c, role, "find_pass_threshold", decision="locate the pass/fail boundary")
        out = {"threshold": th, "boundary": [], "stress": []}
        if c.inputs["source"] == "direct":
            for f in (b["allowed"], b["allowed"] + 1):
                if f <= b["requests"]:
                    r = T.call(c, role, "replay_candidate", {"failures": f}, decision=f"boundary replay at {f} failures")
                    out["boundary"].append({"failures": f, "decision": r["budget"]["decision"],
                                            "meets_target": r["budget"]["candidate"]["meets_target"]})
        else:
            n = th.get("replicas", {}).get("min_passing_replicas")
            for rep in sorted({x for x in (n, c.inputs["candidate_replicas"]) if x}):
                r = T.call(c, role, "replay_candidate", {"replicas": rep}, decision=f"replay at {rep} replicas")
                sp = S.compute(c.db, c.ws, {**c.inputs, "candidate_replicas": rep,
                                            "assumptions": {**c.inputs.get("assumptions", {}), "spike_multiplier": "1.2"}})["budget"]
                out["stress"].append({"replicas": rep, "failures": r["budget"]["candidate"]["failures"],
                                      "decision": r["budget"]["decision"], "failures_at_1_2x_demand": sp["candidate"]["failures"],
                                      "decision_at_1_2x_demand": sp["decision"], "modeled": True})
        out["summary"] = f"candidate {b['decision']}: {b['candidate']['failures']} failures vs {b['allowed']} allowed"
        return out
    if name == "review":
        r = c.computed()
        b = r["budget"]
        rb = T.call(c, role, "rollback_criteria", decision="attach rollback criteria")["rollback"]
        suppressed = b["decision"] == "inconclusive"
        diff = S.config_diff(r)
        p = Proposal(workspace_id=c.ws, run_id=c.run_id, input_hash=acc["input_hash"], decision=b["decision"],
                     title=acc["title"], diff=diff, rollback=[] if suppressed else rb)
        c.db.add(p)
        ev = [("observed" if not r["modeled"] or not (r["buckets"] or {}).get("baseline_modeled") else "calculated",
               "requests", "Requests replayed", b["requests"], "requests", "sum of recorded requests in the window", False),
              ("observed" if not (r["buckets"] or {}).get("baseline_modeled") else "calculated", "baseline_failures",
               "Baseline failures", b["baseline"]["failures"], "requests", "recorded failures of the existing configuration",
               bool((r["buckets"] or {}).get("baseline_modeled"))),
              ("calculated", "allowed", "Failure allowance", b["allowed"], "requests",
               "floor(requests x (100 - target_pct) / 100)", False),
              ("calculated", "candidate_failures", "Candidate failures", b["candidate"]["failures"], "requests",
               "capacity replay of recorded demand" if r["modeled"] else "entered recorded outcome", r["modeled"]),
              ("calculated", "baseline_cost", "Baseline cost", b["baseline"]["cost"], "USD",
               "sum(quantity x dated unit price)" if r["modeled"] else "entered", r["modeled"]),
              ("calculated", "candidate_cost", "Candidate cost", b["candidate"]["cost"], "USD",
               "sum(quantity x dated unit price)" if r["modeled"] else "entered", r["modeled"]),
              ("calculated", "savings_pct", "Nominal savings", b["savings_pct"], "%",
               "(baseline cost - candidate cost) x 100 / baseline cost", False),
              ("calculated", "baseline_success_pct", "Baseline success", b["baseline"]["success_pct"], "%",
               "(requests - failures) x 100 / requests", False),
              ("calculated", "candidate_success_pct", "Candidate success", b["candidate"]["success_pct"], "%",
               "(requests - failures) x 100 / requests", r["modeled"]),
              ("calculated", "engine_decision", "Engine outcome", b["decision"], None,
               "accept iff candidate failures <= allowance and cost is lower; inconclusive if telemetry incomplete", False)]
        sug = None
        if not suppressed and b["decision"] == "reject":
            n = acc.get("threshold", {}).get("replicas", {})
            if n.get("min_passing_replicas") and n["min_passing_replicas"] < n["baseline_replicas"]:
                opt = next(t for t in n["tried"] if t["replicas"] == n["min_passing_replicas"])
                sug = {"text": f"Smallest configuration that meets the target: {opt['replicas']} replicas "
                               f"({opt['failures']} modeled failures, ${opt['cost']}).", "replicas": opt["replicas"]}
            elif c.inputs["source"] == "direct":
                t = acc["threshold"]["threshold"]
                sug = {"text": f"The candidate would pass with at most {t['max_passing_failures']} failures "
                               f"({t['failures_to_remove']} fewer than replayed).", "failures": t["max_passing_failures"]}
        if sug:
            ev.append(("suggestion", "next_option", "Suggested alternative", sug, None, "derived from the boundary replay; not applied", True))
        for kind, key, label, val, unit, src, modeled in ev:
            c.db.add(Evidence(workspace_id=c.ws, run_id=c.run_id, kind=kind, key=key, label=label,
                              value={"v": val}, unit=unit, source=src, modeled=modeled))
        c.db.flush()
        return {"proposal_id": p.id, "suppressed": suppressed, "suggestion": sug,
                "summary": "advice suppressed: telemetry incomplete" if suppressed else f"review packaged: {b['decision']}"}
    raise RuntimeError(name)


def execute(run_id: str) -> None:
    """Runs remaining steps of a run. Safe to call again after pause, crash or resume."""
    with _lock:
        if run_id in _active:
            return
        _active.add(run_id)
    try:
        while True:
            with dbm.session_scope() as db:
                run = db.get(Run, run_id)
                if run is None or run.status in ("completed", "failed", "cancelled"):
                    return
                done = list(db.scalars(select(RunStep).where(RunStep.run_id == run_id).order_by(RunStep.idx)))
                idx = len(done)
                if run.cancel_requested:
                    run.status, run.finished_at = "cancelled", now()
                    emit(db, run, "run.cancelled", {"after_step": idx})
                    return
                if run.status in ("queued", "interrupted"):
                    emit(db, run, "run.started" if idx == 0 else "run.resumed", {"from_step": idx, "mode": run.mode})
                acc: dict = {"input_hash": run.input_hash, "title": ""}
                for s in done:
                    acc.update(s.output or {})
                if idx >= len(STEPS):
                    c = T.Ctx(db, run.workspace_id, run.inputs, run_id=run.id)
                    r = c.computed()
                    run.result = {**r, **{k: acc.get(k) for k in ("drift", "hypotheses", "options", "threshold", "boundary",
                                                                 "stress", "proposal_id", "suppressed", "suggestion")},
                                  "rollback": [] if acc.get("suppressed") else S.rollback_plan(r), "diff": S.config_diff(r)}
                    run.status, run.finished_at = "completed", now()
                    emit(db, run, "run.completed", {"decision": r["budget"]["decision"], "proposal_id": acc.get("proposal_id")})
                    return
                if run.step_through and run.steps_allowed <= idx:
                    if run.status != "paused":
                        run.status = "paused"
                        emit(db, run, "run.paused", {"next_step": STEPS[idx][0], "index": idx})
                    return
                run.status = "running"
                name, role = STEPS[idx]
                emit(db, run, "step.started", {"step": name, "role": role, "index": idx})
            if settings.step_delay_s:
                time.sleep(settings.step_delay_s)
            try:
                with dbm.session_scope() as db:  # one transaction per step: checkpoint + traces + event
                    run = db.get(Run, run_id)
                    from .models import Scenario
                    acc["title"] = db.get(Scenario, run.scenario_id).name
                    c = T.Ctx(db, run.workspace_id, run.inputs, run_id=run.id)
                    with S.Timer() as t:
                        out = _step(name, c, role, acc)
                    db.add(RunStep(workspace_id=run.workspace_id, run_id=run.id, idx=idx, name=name, role=role,
                                   status="completed", output=out, duration_ms=round(t.ms, 3)))
                    emit(db, run, "step.completed", {"step": name, "role": role, "index": idx,
                                                    "summary": out.get("summary", ""), "duration_ms": round(t.ms, 3)})
            except Exception as e:  # noqa: BLE001 - recorded, surfaced, never swallowed
                with dbm.session_scope() as db:
                    run = db.get(Run, run_id)
                    msg = str(e) if isinstance(e, (S.DomainError, ValueError, PermissionError)) else type(e).__name__
                    run.status, run.error, run.finished_at = "failed", msg[:300], now()
                    emit(db, run, "run.failed", {"step": name, "error": run.error})
                return
    finally:
        with _lock:
            _active.discard(run_id)


def start(run_id: str) -> None:
    threading.Thread(target=execute, args=(run_id,), daemon=True, name=f"run-{run_id}").start()


def recover_interrupted() -> int:
    """Called at startup: runs left 'running'/'queued' by a dead process become 'interrupted'."""
    n = 0
    with dbm.session_scope() as db:
        for run in db.scalars(select(Run).where(Run.status.in_(("running", "queued")))):
            if run.id in _active:
                continue
            run.status = "interrupted"
            emit(db, run, "run.interrupted", {"reason": "process restarted; resume continues from the last checkpoint"})
            n += 1
    return n
