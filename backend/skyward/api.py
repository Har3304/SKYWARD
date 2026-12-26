"""HTTP API. Every route resolves the caller's workspace from the bearer token and filters by it."""
from __future__ import annotations

import json
import logging
import time
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Literal

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    Response,
    StreamingResponse,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import __version__, demo, exports, ingest, llm, runs
from . import ask as askm
from . import db as dbm
from . import services as S
from . import tools as T
from .config import settings
from .engine.budget import BudgetInputError
from .models import (
    SCHEMA_VERSION,
    Approval,
    Ask,
    Audit,
    Evidence,
    Import,
    ImportRow,
    Proposal,
    Run,
    RunEvent,
    RunStep,
    Scenario,
    Trace,
    User,
    Workspace,
    now,
)
from .schemas import (
    ApprovalIn,
    AskIn,
    BrushIn,
    MemberCreate,
    ModeIn,
    PolicyIn,
    RowPatch,
    RunCreate,
    ScenarioCreate,
    ScenarioUpdate,
    ThemePrefs,
    WorkspaceCreate,
)
from .security import CAN, HIDDEN, hash_token, hide_sensitive, new_token, redact_text

log = logging.getLogger("skyward")


@asynccontextmanager
async def lifespan(app: FastAPI):
    n = runs.recover_interrupted()
    if n:
        log.warning("marked %d run(s) interrupted after restart", n)
    yield


app = FastAPI(title="SKYWARD API", version=__version__, lifespan=lifespan,
              description="Reliability budget simulator. Simulated/read-only inputs only; nothing here mutates cloud resources.")


def get_db():
    with dbm.session_scope() as s:
        yield s


class Caller:
    def __init__(self, user: User, ws: Workspace, presenter: bool):
        self.user, self.ws = user, ws
        self.presenter = presenter or user.role in ("viewer", "presenter")

    def view(self, obj):
        return hide_sensitive(obj) if self.presenter else obj


def caller(request: Request, db: Session = Depends(get_db), authorization: str | None = Header(default=None),
           presenter: bool = Query(default=False)) -> Caller:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "missing bearer token")
    u = db.scalar(select(User).where(User.token_hash == hash_token(authorization[7:].strip())))
    if u is None:
        raise HTTPException(401, "invalid token")
    return Caller(u, db.get(Workspace, u.workspace_id), presenter)


def need(cap: str):
    def dep(c: Caller = Depends(caller)) -> Caller:
        if c.user.role not in CAN[cap]:
            raise HTTPException(403, f"role '{c.user.role}' may not {cap}")
        return c
    return dep


def owned(db: Session, model, id_: str, c: Caller):
    """Fetch a row only if it belongs to the caller's workspace. Unknown and foreign ids look identical (404)."""
    row = db.get(model, id_)
    if row is None or row.workspace_id != c.ws.id:
        raise HTTPException(404, "not found")
    return row


def audit(db, c: Caller, action: str, target: str = "", detail: dict | None = None, **kw):
    db.add(Audit(workspace_id=c.ws.id, user_id=c.user.id, action=action, target=target, detail={**(detail or {}), **kw}))


@app.exception_handler(S.DomainError)
@app.exception_handler(BudgetInputError)
@app.exception_handler(ingest.IngestError)
async def _domain(_, e):
    return JSONResponse({"detail": str(e)}, status_code=422)


@app.exception_handler(Exception)
async def _crash(_, e):  # never leak internals or request data
    log.error("unhandled %s: %s", type(e).__name__, redact_text(str(e))[:300])
    return JSONResponse({"detail": "internal error"}, status_code=500)


# ------------------------------------------------------------------ meta / session
def provider_status() -> dict:
    p = llm.get_provider()
    ok, why = p.available()
    return {"provider": p.name, "configured": ok, "detail": why, "actor": p.actor,
            "live_verified": False, "model": settings.llm_model or None}


def modes(ws: Workspace) -> list[dict]:
    ps = provider_status()
    return [{"id": "offline", "available": True, "detail": "rules and arithmetic only; no external request"},
            {"id": "assisted", "available": ps["configured"],
             "detail": "model selects evidence tools; verifier checks the answer" if ps["configured"] else
             "unavailable: " + ps["detail"] + ". Asks fall back to the offline workflow."},
            {"id": "bounded", "available": True,
             "detail": "allowlisted internal steps only: " + (", ".join(ws.policy.get("allow", [])) or "none enabled")}]


@app.get("/api/health")
def health():
    return {"status": "ok", "version": __version__, "schema_version": SCHEMA_VERSION}


def _session(db, ws: Workspace, name: str, role: str) -> dict:
    tok = new_token()
    u = User(workspace_id=ws.id, name=name, role=role, token_hash=hash_token(tok))
    db.add(u)
    db.flush()
    return {"token": tok, "user": {"id": u.id, "name": u.name, "role": u.role},
            "workspace": {"id": ws.id, "name": ws.name, "kind": ws.kind}}


@app.post("/api/demo/session", status_code=201)
def demo_session(db: Session = Depends(get_db)):
    """Public demo entry: a NEW isolated workspace with synthetic data. Nothing is shared between visitors."""
    ws = Workspace(name="Demo workspace", kind="demo", policy={"allow": []})
    db.add(ws)
    db.flush()
    out = _session(db, ws, "Demo owner", "owner")
    run_id = demo.seed(db, ws.id, out["user"]["id"])
    db.commit()
    demo.run_now(run_id)
    return out


@app.post("/api/workspaces", status_code=201)
def create_workspace(body: WorkspaceCreate, db: Session = Depends(get_db)):
    """Fresh workspace: empty. Sample records are never added to it."""
    ws = Workspace(name=body.name, kind="fresh", policy={"allow": []})
    db.add(ws)
    db.flush()
    return _session(db, ws, body.owner_name, "owner")


@app.get("/api/me")
def me(c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    return {"user": {"id": c.user.id, "name": c.user.name, "role": c.user.role},
            "workspace": {"id": c.ws.id, "name": c.ws.name, "kind": c.ws.kind, "mode": c.ws.mode, "policy": c.ws.policy},
            "can": sorted(k for k, v in CAN.items() if c.user.role in v), "presenter": c.presenter,
            "modes": modes(c.ws), "provider": provider_status(),
            "theme": {"personal": c.user.theme, "workspace_default": c.ws.theme_default}}


@app.get("/api/members")
def members(c: Caller = Depends(need("admin")), db: Session = Depends(get_db)):
    return [{"id": u.id, "name": u.name, "role": u.role} for u in
            db.scalars(select(User).where(User.workspace_id == c.ws.id).order_by(User.created_at))]


@app.post("/api/members", status_code=201)
def add_member(body: MemberCreate, c: Caller = Depends(need("admin")), db: Session = Depends(get_db)):
    out = _session(db, c.ws, body.name, body.role)
    audit(db, c, "member.create", out["user"]["id"], role=body.role)
    return out


def approval_state(db, a: Approval, p: Proposal) -> str:
    run = db.get(Run, p.run_id)
    sc = db.get(Scenario, run.scenario_id)
    if a.revoked:
        return "revoked"
    if a.input_hash != S.input_hash(db, a.workspace_id, sc.inputs):
        return "stale"
    if a.expires_at <= now():
        return "expired"
    return "approved" if a.action == "approve_change" else "rejected"


def recheck_pending(db, ws_id: str, revoke: bool) -> list[dict]:
    out = []
    for a in db.scalars(select(Approval).where(Approval.workspace_id == ws_id, Approval.revoked.is_(False))):
        st = approval_state(db, a, db.get(Proposal, a.proposal_id))
        if st in ("stale", "expired"):
            out.append({"approval_id": a.id, "state": st})
            if revoke:
                a.revoked = True
    return out


@app.put("/api/workspace/mode")
def set_mode(body: ModeIn, c: Caller = Depends(need("admin")), db: Session = Depends(get_db)):
    """Switching mode never deletes work. Pending approvals are rechecked against current data."""
    m = next(x for x in modes(c.ws) if x["id"] == body.mode)
    prev, c.ws.mode = c.ws.mode, body.mode
    rechecked = recheck_pending(db, c.ws.id, revoke=False)
    audit(db, c, "mode.set", body.mode, previous=prev)
    return {"mode": body.mode, "available": m["available"], "detail": m["detail"], "rechecked": rechecked,
            "preserved": {"scenarios": len(list(db.scalars(select(Scenario.id).where(Scenario.workspace_id == c.ws.id)))),
                          "runs": len(list(db.scalars(select(Run.id).where(Run.workspace_id == c.ws.id))))}}


@app.put("/api/workspace/policy")
def set_policy(body: PolicyIn, c: Caller = Depends(need("admin")), db: Session = Depends(get_db)):
    c.ws.policy = {"allow": sorted(set(body.allow))}
    audit(db, c, "policy.set", detail=c.ws.policy)
    return c.ws.policy


@app.post("/api/workspace/reset")
def reset(c: Caller = Depends(need("admin")), db: Session = Depends(get_db)):
    """One-click reset. Demo workspaces are re-seeded; fresh workspaces are only emptied."""
    demo.wipe(db, c.ws.id)
    c.ws.mode, c.ws.policy = "offline", {"allow": []}
    run_id = demo.seed(db, c.ws.id, c.user.id) if c.ws.kind == "demo" else None
    db.commit()
    if run_id:
        demo.run_now(run_id)
    return {"reset": True, "reseeded": c.ws.kind == "demo"}


# ------------------------------------------------------------------ theme
@app.put("/api/theme")
def put_theme(body: ThemePrefs, c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    c.user.theme = body.model_dump()
    return c.user.theme


@app.delete("/api/theme")
def reset_theme(c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    c.user.theme = None
    return {"personal": None, "workspace_default": c.ws.theme_default}


@app.put("/api/workspace/theme")
def put_ws_theme(body: ThemePrefs, c: Caller = Depends(need("admin")), db: Session = Depends(get_db)):
    c.ws.theme_default = body.model_dump()
    return c.ws.theme_default


# ------------------------------------------------------------------ imports
def imp_json(db, imp: Import, with_rows=False) -> dict:
    rows = ingest.rows_of(db, imp)
    out = {"id": imp.id, "kind": imp.kind, "filename": imp.filename, "sha256": imp.sha256, "status": imp.status,
           "transform_version": imp.transform_version, "created_at": S.iso(imp.created_at), "summary": ingest.summary(rows)}
    if with_rows:
        out["rows"] = [{"id": r.id, "row_no": r.row_no, "raw": r.raw, "corrected": r.corrected,
                        "status": r.status, "reason": r.reason} for r in rows[:500]]
        out["rows_truncated"] = len(rows) > 500
    return out


@app.get("/api/imports/kinds")
def kinds(c: Caller = Depends(need("read"))):
    return {k: {"required": v} for k, v in ingest.KINDS.items()}


@app.post("/api/imports/preview", status_code=201)
async def import_preview(kind: str = Form(...), file: UploadFile = File(...), c: Caller = Depends(need("write")),
                         db: Session = Depends(get_db)):
    raw = await file.read(settings.max_upload_bytes + 1)
    imp = ingest.preview(db, c.ws.id, c.user.id, kind, file.filename or "upload.csv", raw)
    audit(db, c, "import.preview", imp.id, kind=kind)
    return c.view(imp_json(db, imp, True))


@app.get("/api/imports")
def list_imports(c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    return [imp_json(db, i) for i in db.scalars(select(Import).where(Import.workspace_id == c.ws.id).order_by(Import.created_at))]


@app.get("/api/imports/{id}")
def get_import(id: str, c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    return c.view(imp_json(db, owned(db, Import, id, c), True))


@app.get("/api/imports/{id}/original")
def original(id: str, c: Caller = Depends(need("admin")), db: Session = Depends(get_db)):
    imp = owned(db, Import, id, c)
    if c.presenter:
        raise HTTPException(403, "originals are not available in presenter view")
    return PlainTextResponse(imp.raw.decode(), headers={"X-Content-SHA256-As-Uploaded": imp.sha256})


@app.patch("/api/imports/{id}/rows/{row_id}")
def patch_row(id: str, row_id: str, body: RowPatch, c: Caller = Depends(need("write")), db: Session = Depends(get_db)):
    imp = owned(db, Import, id, c)
    row = owned(db, ImportRow, row_id, c)
    if row.import_id != imp.id:
        raise HTTPException(404, "not found")
    ingest.correct(db, imp, row, body.corrected, c.user.id)
    audit(db, c, "import.correct", row.id)
    return imp_json(db, imp, True)


def _after_data_change(db, c: Caller) -> dict:
    """Facts changed: refresh scenario hashes; bounded mode may revoke stale approvals / re-run (allowlisted)."""
    changed, auto = [], []
    allow = c.ws.policy.get("allow", []) if c.ws.mode == "bounded" else []
    for sc in db.scalars(select(Scenario).where(Scenario.workspace_id == c.ws.id)):
        try:
            h = S.input_hash(db, c.ws.id, sc.inputs)
        except S.DomainError:
            continue
        if h != sc.input_hash:
            sc.input_hash, sc.version, sc.updated_at = h, sc.version + 1, now()
            changed.append(sc.id)
            if "auto_rerun_on_change" in allow:
                r = Run(workspace_id=c.ws.id, scenario_id=sc.id, scenario_version=sc.version, input_hash=h,
                        inputs=sc.inputs, mode="bounded", created_by=c.user.id)
                db.add(r)
                db.flush()
                auto.append(r.id)
                audit(db, c, "auto.rerun", r.id, policy="auto_rerun_on_change")
    stale = recheck_pending(db, c.ws.id, revoke="auto_revoke_stale_approvals" in allow)
    return {"scenarios_changed": changed, "stale_approvals": stale, "auto_runs": auto}


@app.post("/api/imports/{id}/{op}")
def import_op(id: str, op: Literal["commit", "revert", "reprocess"], c: Caller = Depends(need("write")),
              db: Session = Depends(get_db)):
    imp = owned(db, Import, id, c)
    n = {"commit": ingest.commit, "revert": ingest.revert, "reprocess": ingest.reprocess}[op](db, imp)
    audit(db, c, f"import.{op}", imp.id, records=n)
    eff = _after_data_change(db, c)
    db.commit()
    for rid in eff["auto_runs"]:
        runs.start(rid)
    return {**imp_json(db, imp), "records": n, "effects": eff}


@app.get("/api/topology")
def topology(c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    return S.topology(db, c.ws.id)


@app.get("/api/waterfall")
def waterfall(c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    return S.waterfall(db, c.ws.id)


# ------------------------------------------------------------------ scenarios
def sc_json(sc: Scenario, c: Caller) -> dict:
    return {"id": sc.id, "name": sc.name, "source": sc.source, "inputs": c.view(sc.inputs), "version": sc.version,
            "input_hash": sc.input_hash, "updated_at": S.iso(sc.updated_at)}


@app.get("/api/scenarios")
def list_scenarios(c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    return [sc_json(s, c) for s in db.scalars(select(Scenario).where(Scenario.workspace_id == c.ws.id).order_by(Scenario.created_at))]


@app.post("/api/scenarios", status_code=201)
def create_scenario(body: ScenarioCreate, c: Caller = Depends(need("write")), db: Session = Depends(get_db)):
    inputs = S.dump_inputs(body.inputs)
    S.compute(db, c.ws.id, inputs)  # validates dependencies before anything is stored
    sc = Scenario(workspace_id=c.ws.id, name=body.name, source=body.inputs.source, inputs=inputs,
                  input_hash=S.input_hash(db, c.ws.id, inputs), created_by=c.user.id)
    db.add(sc)
    db.flush()
    audit(db, c, "scenario.create", sc.id)
    return sc_json(sc, c)


@app.get("/api/scenarios/{id}")
def get_scenario(id: str, c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    return sc_json(owned(db, Scenario, id, c), c)


@app.put("/api/scenarios/{id}")
def update_scenario(id: str, body: ScenarioUpdate, c: Caller = Depends(need("write")), db: Session = Depends(get_db)):
    sc = owned(db, Scenario, id, c)
    inputs = S.dump_inputs(body.inputs)
    S.compute(db, c.ws.id, inputs)
    sc.inputs, sc.source, sc.name = inputs, body.inputs.source, body.name or sc.name
    eff = _after_data_change(db, c)
    audit(db, c, "scenario.update", sc.id, version=sc.version)
    db.commit()
    for rid in eff["auto_runs"]:
        runs.start(rid)
    return {**sc_json(sc, c), "effects": eff}


@app.post("/api/scenarios/{id}/evaluate")
def evaluate(id: str, body: ScenarioUpdate | None = None, c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    """Synchronous what-if with optional edited inputs. Nothing is stored."""
    sc = owned(db, Scenario, id, c)
    inputs = S.dump_inputs(body.inputs) if body else sc.inputs
    r = S.compute(db, c.ws.id, inputs)
    h, body = exports.headline(r["budget"])
    return c.view({**r, "diff": S.config_diff(r), "input_hash": S.input_hash(db, c.ws.id, inputs), "stored": False,
                   "headline": h, "summary": body, "table": exports.table(r["budget"])})


@app.post("/api/scenarios/{id}/brush")
def brush(id: str, body: BrushIn, c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    return S.brush(db, c.ws.id, owned(db, Scenario, id, c).inputs, body.lo, body.hi)


# ------------------------------------------------------------------ runs
def run_json(db, run: Run, c: Caller, full=True) -> dict:
    out = {"id": run.id, "scenario_id": run.scenario_id, "scenario_version": run.scenario_version, "mode": run.mode,
           "status": run.status, "step_through": run.step_through, "input_hash": run.input_hash, "error": run.error,
           "created_at": S.iso(run.created_at), "finished_at": S.iso(run.finished_at),
           "decision": (run.result or {}).get("budget", {}).get("decision")}
    if full:
        sc = db.get(Scenario, run.scenario_id)
        out["current"] = sc is not None and sc.input_hash == run.input_hash
        out["result"] = c.view(run.result)
        if run.result:
            h, body = exports.headline(run.result["budget"])
            out["headline"], out["summary"], out["table"] = h, body, exports.table(run.result["budget"])
        out["steps"] = [{"index": s.idx, "name": s.name, "role": s.role, "status": s.status, "duration_ms": s.duration_ms,
                         "summary": (s.output or {}).get("summary", "")} for s in
                        db.scalars(select(RunStep).where(RunStep.run_id == run.id).order_by(RunStep.idx))]
        out["plan"] = [{"name": n, "role": r} for n, r in runs.STEPS]
        out["suggested_questions"] = askm.suggestions(run.result)
    return out


@app.post("/api/runs", status_code=202)
def create_run(body: RunCreate, c: Caller = Depends(need("write")), db: Session = Depends(get_db),
               idempotency_key: str | None = Header(default=None, max_length=80)):
    sc = owned(db, Scenario, body.scenario_id, c)
    if idempotency_key:
        ex = db.scalar(select(Run).where(Run.workspace_id == c.ws.id, Run.idempotency_key == idempotency_key))
        if ex:
            return JSONResponse({**run_json(db, ex, c, False), "idempotent_replay": True}, status_code=200)
    h = S.input_hash(db, c.ws.id, sc.inputs)
    run = Run(workspace_id=c.ws.id, scenario_id=sc.id, scenario_version=sc.version, input_hash=h, inputs=sc.inputs,
              mode=c.ws.mode, step_through=body.step_through, idempotency_key=idempotency_key, created_by=c.user.id)
    db.add(run)
    try:
        db.flush()
    except IntegrityError:  # concurrent request with the same key won the race
        db.rollback()
        ex = db.scalar(select(Run).where(Run.workspace_id == c.ws.id, Run.idempotency_key == idempotency_key))
        return JSONResponse({**run_json(db, ex, c, False), "idempotent_replay": True}, status_code=200)
    audit(db, c, "run.create", run.id)
    db.commit()
    runs.start(run.id)
    return run_json(db, run, c, False)


@app.get("/api/runs")
def list_runs(c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    names = {s.id: s.name for s in db.scalars(select(Scenario).where(Scenario.workspace_id == c.ws.id))}
    return [{**run_json(db, r, c, False), "scenario": names.get(r.scenario_id)} for r in
            db.scalars(select(Run).where(Run.workspace_id == c.ws.id).order_by(Run.created_at.desc()))]


@app.get("/api/runs/{id}")
def get_run(id: str, c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    return run_json(db, owned(db, Run, id, c), c)


@app.post("/api/runs/{id}/cancel")
def run_cancel(id: str, c: Caller = Depends(need("write")), db: Session = Depends(get_db)):
    return run_op(id, "cancel", c, db)


@app.post("/api/runs/{id}/step")
def run_step(id: str, c: Caller = Depends(need("write")), db: Session = Depends(get_db)):
    return run_op(id, "step", c, db)


@app.post("/api/runs/{id}/resume")
def run_resume(id: str, c: Caller = Depends(need("write")), db: Session = Depends(get_db)):
    return run_op(id, "resume", c, db)


def run_op(id: str, op: str, c: Caller, db: Session):
    run = owned(db, Run, id, c)
    if op == "cancel":
        if run.status in ("completed", "failed", "cancelled"):
            raise HTTPException(409, f"run already {run.status}")
        run.cancel_requested = True
    elif op == "step":
        if run.status != "paused":
            raise HTTPException(409, "run is not paused")
        run.steps_allowed += 1
    else:
        if run.status not in ("interrupted", "paused"):
            raise HTTPException(409, "only interrupted or paused runs can be resumed")
        if run.status == "paused":
            run.step_through = False
    audit(db, c, f"run.{op}", run.id)
    db.commit()
    runs.start(run.id)
    return run_json(db, run, c, False)


@app.get("/api/runs/{id}/events")
def events(id: str, request: Request, after: int = 0, wait: float = Query(default=25, le=60),
           last_event_id: str | None = Header(default=None), c: Caller = Depends(need("read")),
           db: Session = Depends(get_db)):
    """Server-sent events. Reconnect with Last-Event-ID (or ?after=seq); sequence numbers are unique per run."""
    run = owned(db, Run, id, c)
    run_id, start = run.id, max(after, int(last_event_id) if (last_event_id or "").isdigit() else 0)

    def gen():
        seq, deadline = start, time.monotonic() + wait
        while True:
            with dbm.session_scope() as s:
                evs = list(s.scalars(select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.seq > seq).order_by(RunEvent.seq)))
                status = s.get(Run, run_id).status
            for e in evs:
                seq = e.seq
                yield f"id: {e.seq}\nevent: {e.type}\ndata: {json.dumps({'seq': e.seq, 'type': e.type, 'ts': S.iso(e.ts), **e.payload})}\n\n"
            if status in ("completed", "failed", "cancelled", "paused", "interrupted") and not evs:
                yield f"event: idle\ndata: {json.dumps({'status': status, 'last_seq': seq})}\n\n"
                return
            if time.monotonic() > deadline:
                yield ": reconnect\n\n"
                return
            time.sleep(0.15)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-store"})


@app.get("/api/runs/{id}/trace")
def trace(id: str, c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    run = owned(db, Run, id, c)
    rows = db.scalars(select(Trace).where(Trace.workspace_id == c.ws.id, Trace.run_id == run.id).order_by(Trace.ask_id, Trace.seq))
    return {"run_id": run.id, "roles": T.ROLE_SPEC, "role_tools": {k: sorted(v) for k, v in T.ROLE_TOOLS.items()},
            "entries": [{"seq": t.seq, "ask_id": t.ask_id, "role": t.role, "actor": t.actor, "decision": t.decision,
                         "tool": t.tool, "params": c.view(t.params), "result": c.view(t.result),
                         "evidence_refs": t.evidence_refs, "duration_ms": t.duration_ms, "cost_usd": t.cost_usd,
                         "ts": S.iso(t.ts)} for t in rows]}


def evidence_rows(db, run: Run) -> list[dict]:
    return [{"id": e.id, "kind": e.kind, "key": e.key, "label": e.label, "value": e.value["v"], "unit": e.unit,
             "source": e.source, "modeled": e.modeled} for e in
            db.scalars(select(Evidence).where(Evidence.run_id == run.id).order_by(Evidence.kind, Evidence.key))]


def approvals_of(db, p: Proposal, c: Caller) -> list[dict]:
    out = []
    for a in db.scalars(select(Approval).where(Approval.proposal_id == p.id).order_by(Approval.created_at)):
        u = db.get(User, a.reviewer_id)
        out.append({"id": a.id, "action": a.action, "state": approval_state(db, a, p), "note": a.note,
                    "reviewer": HIDDEN if c.presenter else (u.name if u else "removed user"),
                    "reviewer_role": u.role if u else None, "input_hash": a.input_hash,
                    "created_at": S.iso(a.created_at), "expires_at": S.iso(a.expires_at)})
    return out


@app.get("/api/runs/{id}/evidence")
def evidence(id: str, c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    run = owned(db, Run, id, c)
    ev = c.view(evidence_rows(db, run))
    p = db.scalar(select(Proposal).where(Proposal.run_id == run.id))
    for a in (approvals_of(db, p, c) if p else []):  # human decisions are a separate kind, never merged with model output
        ev.append({"id": a["id"], "kind": "decision", "key": "human_review", "label": f"Human review by {a['reviewer']}",
                   "value": f"{a['action']} ({a['state']})", "unit": None, "source": "recorded approval", "modeled": False})
    return ev


# ------------------------------------------------------------------ ask
@app.post("/api/runs/{id}/ask")
def ask(id: str, body: AskIn, c: Caller = Depends(need("ask")), db: Session = Depends(get_db)):
    run = owned(db, Run, id, c)
    if run.status != "completed":
        raise HTTPException(409, "ask is available once the run has completed")
    rec = Ask(workspace_id=c.ws.id, run_id=run.id, question=redact_text(body.question), mode=c.ws.mode, answer={}, created_by=c.user.id)
    db.add(rec)
    db.flush()
    ctx = T.Ctx(db, c.ws.id, run.inputs, run_id=run.id, ask_id=rec.id)
    prov = llm.get_provider()
    if c.ws.mode == "assisted" and prov.available()[0]:
        ans = askm.answer_assisted(ctx, body.question, prov)
    else:
        ans = askm.answer_offline(ctx, body.question)
        if c.ws.mode == "assisted":
            ans["fallback"] = {"reason": "not_configured", "detail": prov.available()[1]}
    ans["mode"] = c.ws.mode
    rec.answer = ans
    return {"id": rec.id, "question": rec.question, **c.view(ans)}


@app.get("/api/runs/{id}/asks")
def asks(id: str, c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    run = owned(db, Run, id, c)
    return [{"id": a.id, "question": a.question, "created_at": S.iso(a.created_at), **c.view(a.answer)} for a in
            db.scalars(select(Ask).where(Ask.workspace_id == c.ws.id, Ask.run_id == run.id).order_by(Ask.created_at))]


# ------------------------------------------------------------------ review
@app.get("/api/proposals/{id}")
def proposal(id: str, c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    p = owned(db, Proposal, id, c)
    run = db.get(Run, p.run_id)
    sc = db.get(Scenario, run.scenario_id)
    cur = S.input_hash(db, c.ws.id, sc.inputs)
    return {"id": p.id, "run_id": p.run_id, "title": p.title, "engine_decision": p.decision, "diff": c.view(p.diff),
            "rollback": p.rollback, "input_hash": p.input_hash, "current_input_hash": cur, "current": cur == p.input_hash,
            "approvals": approvals_of(db, p, c), "created_at": S.iso(p.created_at)}


@app.post("/api/proposals/{id}/approvals", status_code=201)
def approve(id: str, body: ApprovalIn, c: Caller = Depends(need("review")), db: Session = Depends(get_db)):
    p = owned(db, Proposal, id, c)
    run = db.get(Run, p.run_id)
    cur = S.input_hash(db, c.ws.id, db.get(Scenario, run.scenario_id).inputs)
    if body.input_hash != p.input_hash or cur != p.input_hash:
        raise HTTPException(409, "inputs changed since this proposal was computed; replay before reviewing")
    if p.decision == "inconclusive" and body.action == "approve_change":
        raise HTTPException(409, "cannot approve: no conclusion was reached on incomplete telemetry")
    a = Approval(workspace_id=c.ws.id, proposal_id=p.id, input_hash=p.input_hash, action=body.action,
                 reviewer_id=c.user.id, note=redact_text(body.note),
                 expires_at=now() + timedelta(hours=settings.approval_ttl_hours))
    db.add(a)
    db.flush()
    audit(db, c, "approval.create", a.id, decision=body.action)
    return approvals_of(db, p, c)[-1]


@app.get("/api/reviews")
def reviews(c: Caller = Depends(need("read")), db: Session = Depends(get_db)):
    out = []
    for p in db.scalars(select(Proposal).where(Proposal.workspace_id == c.ws.id).order_by(Proposal.created_at.desc())):
        ap = approvals_of(db, p, c)
        out.append({"proposal_id": p.id, "run_id": p.run_id, "title": p.title, "engine_decision": p.decision,
                    "created_at": S.iso(p.created_at), "approvals": ap, "state": ap[-1]["state"] if ap else "awaiting review"})
    return out


@app.get("/api/audit")
def audit_log(c: Caller = Depends(need("admin")), db: Session = Depends(get_db)):
    return [{"ts": S.iso(a.ts), "action": a.action, "target": a.target, "detail": a.detail} for a in
            db.scalars(select(Audit).where(Audit.workspace_id == c.ws.id).order_by(Audit.ts.desc()).limit(200))]


PRESETS = {"neural-nexus": ("#0B1120", "#151F35", "#EEF4FF", "#81E6D9", "sans-serif"),
           "porcelain": ("#F4F5F8", "#FFFFFF", "#19273A", "#2949B5", "Georgia,serif"),
           "blueprint": ("#062B46", "#103B59", "#F2FAFF", "#80DEFF", "sans-serif"),
           "copper-atelier": ("#F8F0E5", "#FFFBF5", "#36241B", "#993D18", "Georgia,serif"),
           "orchid": ("#211633", "#32244A", "#FCF6FF", "#E4B6FF", "sans-serif"),
           "field-notes": ("#EAF2EB", "#FAFFFA", "#16392E", "#086149", "sans-serif")}


@app.get("/api/runs/{id}/export")
def export(id: str, format: Literal["md", "json", "csv", "html"] = "md", preset: str = "porcelain",
           c: Caller = Depends(need("export")), db: Session = Depends(get_db)):
    run = owned(db, Run, id, c)
    if run.status != "completed":
        raise HTTPException(409, "only completed runs can be exported")
    p = db.scalar(select(Proposal).where(Proposal.run_id == run.id))
    sc = db.get(Scenario, run.scenario_id)
    doc = exports.document(c.view(run_json(db, run, c)), {"name": sc.name}, approvals_of(db, p, c) if p else [],
                           c.view(evidence_rows(db, run)), "presenter (identifiers hidden)" if c.presenter else f"internal ({c.user.role})")
    audit(db, c, "export", run.id, format=format, presenter=c.presenter)
    name = f"skyward-change-review-{run.id}.{format}"
    hdr = {"Content-Disposition": f'attachment; filename="{name}"'}
    if format == "json":
        return Response(exports.dumps(doc), media_type="application/json", headers=hdr)
    if format == "csv":
        return Response(exports.to_csv(doc), media_type="text/csv", headers=hdr)
    if format == "html":
        bg, card, ink, accent, font = PRESETS.get(preset, PRESETS["porcelain"])
        return Response(exports.to_html(doc, dict(bg=bg, card=card, ink=ink, accent=accent, font=font)), media_type="text/html", headers=hdr)
    return Response(exports.to_md(doc), media_type="text/markdown", headers=hdr)


# ------------------------------------------------------------------ static UI (built frontend)
_static = Path(settings.static_dir)


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "not found")
    f = (_static / path).resolve()
    if path and f.is_file() and _static.resolve() in f.parents:
        return FileResponse(f)
    idx = _static / "index.html"
    if idx.is_file():
        return FileResponse(idx, headers={"Cache-Control": "no-store"})
    return PlainTextResponse("SKYWARD API is running. Build the UI with: cd frontend && npm ci && npm run build", status_code=200)
