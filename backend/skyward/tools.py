"""Tool registry with per-role permissions. Every call is traced with sanitised parameters."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import services as S
from .engine import budget
from .models import Trace
from .security import redact_secrets


@dataclass
class Ctx:
    db: Session
    ws: str
    inputs: dict
    run_id: str | None = None
    ask_id: str | None = None
    cache: dict = field(default_factory=dict)

    def computed(self) -> dict:
        if "c" not in self.cache:
            self.cache["c"] = S.compute(self.db, self.ws, self.inputs)
        return self.cache["c"]


def t_budget_summary(c: Ctx) -> dict:
    r = c.computed()
    return {"budget": r["budget"], "modeled": r["modeled"], "notes": r["notes"]}


def t_completeness(c: Ctx) -> dict:
    return c.computed()["completeness"]


def t_bucket_breakdown(c: Ctx, top: int = 3) -> dict:
    r = c.computed()
    if not r["buckets"]:
        return {"available": False, "reason": "direct input has no time buckets"}
    rows = sorted(r["buckets"]["candidate"], key=lambda x: -x["failures"])[:max(1, min(int(top), 10))]
    return {"available": True, "top_candidate_buckets": [
        {k: x[k] for k in ("ts", "demand", "overflow", "failures", "utilization_pct")} for x in rows]}


def t_replay_candidate(c: Ctx, failures: int | None = None, replicas: int | None = None) -> dict:
    """What-if only. Nothing is stored and nothing outside SKYWARD is touched."""
    if c.inputs["source"] == "direct":
        if failures is None or isinstance(failures, bool) or not isinstance(failures, int):
            raise ValueError("direct scenarios replay with an integer 'failures'")
        return {"what_if": {"failures": failures},
                "budget": S.compute(c.db, c.ws, c.inputs, override_candidate_failures=failures)["budget"]}
    if replicas is None or isinstance(replicas, bool) or not isinstance(replicas, int) or replicas < 1:
        raise ValueError("telemetry scenarios replay with a positive integer 'replicas'")
    r = S.compute(c.db, c.ws, {**c.inputs, "candidate_replicas": replicas})
    return {"what_if": {"replicas": replicas}, "budget": r["budget"], "modeled": True}


def t_find_pass_threshold(c: Ctx) -> dict:
    b = c.computed()["budget"]
    out = {"threshold": budget.pass_threshold(b["requests"], b["target_pct"], b["candidate"]["failures"])}
    m = S.min_passing_replicas(c.db, c.ws, c.inputs)
    if m:
        out["replicas"] = m
    return out


def t_cost_items(c: Ctx) -> dict:
    return c.computed()["cost"]


def t_rollback(c: Ctx) -> dict:
    return {"rollback": S.rollback_plan(c.computed())}


def t_detect_drift(c: Ctx) -> dict:
    return S.detect_drift(c.db, c.ws, c.inputs)


def t_rank_hypotheses(c: Ctx) -> dict:
    return S.rank_hypotheses(c.db, c.ws, c.inputs)


def t_propose_configs(c: Ctx) -> dict:
    r = c.computed()
    m = S.min_passing_replicas(c.db, c.ws, c.inputs)
    if m is None:
        b = r["budget"]
        return {"options": [{"label": "candidate (as entered)", "failures": b["candidate"]["failures"],
                             "cost": b["candidate"]["cost"], "decision": b["decision"]}], "min_passing": None}
    return {"options": [{"label": f"{t['replicas']} replicas", **t} for t in m["tried"]],
            "min_passing": m["min_passing_replicas"], "baseline_replicas": m["baseline_replicas"]}


TOOLS: dict[str, tuple[Callable, str, dict]] = {
    "budget_summary": (t_budget_summary, "Requests, target, allowance, both options, savings and the engine decision.", {}),
    "telemetry_completeness": (t_completeness, "Whether every expected telemetry bucket is present.", {}),
    "bucket_breakdown": (t_bucket_breakdown, "Buckets where the candidate fails most.", {"top": "int 1-10"}),
    "replay_candidate": (t_replay_candidate, "What-if replay with another failure count (direct) or replica count (telemetry).",
                         {"failures": "int", "replicas": "int"}),
    "find_pass_threshold": (t_find_pass_threshold, "Largest failure count / smallest replica count that meets the target.", {}),
    "cost_items": (t_cost_items, "Itemised modeled cost of both options.", {}),
    "rollback_criteria": (t_rollback, "Rollback triggers attached to the proposal.", {}),
    "detect_drift": (t_detect_drift, "Compare telemetry before and after deployment markers.", {}),
    "rank_hypotheses": (t_rank_hypotheses, "Ranked causes with evidence and counterevidence.", {}),
    "propose_configs": (t_propose_configs, "Smaller configurations with modeled cost and failures.", {}),
}

ROLE_TOOLS = {
    "monitor": {"telemetry_completeness", "detect_drift"},
    "investigator": {"rank_hypotheses", "budget_summary", "bucket_breakdown", "telemetry_completeness",
                     "find_pass_threshold", "replay_candidate", "cost_items", "rollback_criteria"},
    "cost_agent": {"propose_configs", "cost_items"},
    "replay_worker": {"replay_candidate", "budget_summary", "find_pass_threshold"},
    "reviewer": {"rollback_criteria", "budget_summary"},
}
ROLE_SPEC = {
    "monitor": {"input": "scenario inputs", "output": "completeness + drift findings", "stop": "all markers in window checked"},
    "investigator": {"input": "scenario inputs / question", "output": "ranked hypotheses or evidence-linked answer",
                     "stop": "final answer, max steps, token/cost ceiling, or telemetry incomplete"},
    "cost_agent": {"input": "baseline config + prices", "output": "smaller configurations with cost", "stop": "1..baseline replicas enumerated"},
    "replay_worker": {"input": "options", "output": "budget result per option + boundary/stress replays", "stop": "all options replayed or cancel"},
    "reviewer": {"input": "replay results", "output": "sandbox diff + rollback plan (never applied)", "stop": "proposal stored"},
}


class ToolDenied(PermissionError):
    pass


def call(c: Ctx, role: str, tool: str, args: dict | None = None, *, actor: str = "fixed_workflow",
         decision: str = "", evidence_refs: list | None = None) -> dict:
    args = dict(args or {})
    if tool not in TOOLS or tool not in ROLE_TOOLS.get(role, ()):
        _trace(c, role, "verifier", f"denied: role '{role}' may not call '{tool}'", tool, args, {"denied": True}, 0, [])
        raise ToolDenied(f"role '{role}' may not call tool '{tool}'")
    fn, _, schema = TOOLS[tool]
    unknown = set(args) - set(schema)
    if unknown:
        raise ValueError(f"unknown argument(s) for {tool}: {sorted(unknown)}")
    with S.Timer() as t:
        res = fn(c, **args)
    _trace(c, role, actor, decision or f"call {tool}", tool, args, _digest(res), t.ms, evidence_refs or [])
    return res


def _digest(res: dict) -> dict:
    """Keep traces small: store scalars and short lists, summarise large arrays."""
    out = {}
    for k, v in res.items():
        if isinstance(v, list) and len(v) > 12:
            out[k] = {"items": len(v)}
        else:
            out[k] = v
    return redact_secrets(out)


def _trace(c: Ctx, role, actor, decision, tool, params, result, ms, refs, cost: str | None = "0") -> None:
    col = Trace.run_id if c.ask_id is None else Trace.ask_id
    key = c.run_id if c.ask_id is None else c.ask_id
    seq = (c.db.scalar(select(func.max(Trace.seq)).where(col == key)) or 0) + 1
    c.db.add(Trace(workspace_id=c.ws, run_id=c.run_id, ask_id=c.ask_id, seq=seq, role=role, actor=actor,
                   decision=decision[:300], tool=tool, params=redact_secrets(params), result=result,
                   evidence_refs=refs, duration_ms=round(ms, 3), cost_usd=cost))
    c.db.flush()


def note(c: Ctx, role: str, actor: str, decision: str, result: dict | None = None, ms: float = 0,
         cost: str | None = "0") -> None:
    _trace(c, role, actor, decision, None, {}, redact_secrets(result or {}), ms, [], cost)
